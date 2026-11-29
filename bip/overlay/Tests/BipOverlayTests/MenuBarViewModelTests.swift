import BipOverlayCore
import CoreGraphics
import Foundation
import XCTest

final class MenuBarViewModelTests: XCTestCase {
    private let screen = ScreenGeometry(size: CGSize(width: 1440, height: 900))
    private let t0 = Date(timeIntervalSince1970: 1_764_350_000)

    private func connectedEngine() -> ChoreographyEngine {
        ChoreographyEngine(screen: screen, connectionState: .connected, now: t0)
    }

    private func tool(
        _ tool: String,
        turn: String,
        step: Int = 1,
        args: [String: JSONValue] = [:],
        status: String = "ok",
        ms: Int? = nil,
        detail: String? = nil
    ) -> IPCEvent {
        .toolEvent(ToolEvent(turnId: turn, step: step, tool: tool, args: args, status: status, ms: ms, detail: detail))
    }

    // MARK: Menu copy

    func testFreshMenuReadsReadyOfflineWithZeroBytesUploaded() {
        let model = MenuBarViewModel().presentation(engine: connectedEngine(), mood: .idle)

        XCTAssertEqual(model.title, "Bip")
        XCTAssertEqual(model.stateText, "Ready")
        XCTAssertEqual(model.tone, .ready)
        XCTAssertTrue(model.isActive)

        XCTAssertEqual(model.privacyText, "Offline · 0 B uploaded")
        XCTAssertTrue(model.isPrivacyClean)
        XCTAssertNil(model.latencyBadge, "no latency badge before the first measured turn")
        XCTAssertNil(model.latencyDetail)

        XCTAssertEqual(model.modelName, "Distil Qwen3.5 2B Q8")
        XCTAssertEqual(model.modelID, "distil-qwen35-2b-q8")
        XCTAssertEqual(model.voiceName, "Playful Best Friend")
        XCTAssertEqual(model.voiceID, "CUBXfiuKCI89YAL4")

        XCTAssertTrue(model.mascotEnabled)
        XCTAssertTrue(model.speechBubblesEnabled)
        XCTAssertEqual(model.mascotStyleID, "dot")
        XCTAssertEqual(model.mascotStyleName, "Blue Dot")
        XCTAssertTrue(model.recentActions.isEmpty)
    }

    func testSubtitleAndToneFollowMoodConnectionAndTheMasterSwitch() {
        var menu = MenuBarViewModel()
        let online: ChoreographyEngine = {
            var engine = connectedEngine()
            engine.apply(.status(StatusEvent(state: .idle, offline: false)), now: t0)
            return engine
        }()

        // Idle: one word; the privacy line and the tone tell offline and online apart.
        XCTAssertEqual(menu.stateText(engine: connectedEngine(), mood: .idle), "Ready")
        XCTAssertEqual(menu.stateText(engine: ChoreographyEngine(screen: screen, connectionState: .mock, now: t0), mood: .idle), "Ready")
        XCTAssertEqual(menu.stateText(engine: online, mood: .idle), "Ready")
        XCTAssertEqual(menu.privacyText(engine: online), "Online · cloud assist")
        XCTAssertEqual(menu.statusTone(engine: connectedEngine(), mood: .idle), .ready)
        XCTAssertEqual(menu.statusTone(engine: online, mood: .idle), .cloud)
        for state in [ConnectionState.connecting, .disconnected("connect failed")] {
            let waiting = ChoreographyEngine(screen: screen, connectionState: state, now: t0)
            XCTAssertEqual(menu.stateText(engine: waiting, mood: .idle), "Waiting for Bip core")
            XCTAssertEqual(menu.statusTone(engine: waiting, mood: .idle), .waiting)
        }

        // Mid-turn: the mascot's mood names the state.
        let expected: [(MascotMood, String, MenuBarStatusTone)] = [
            (.listening, "Listening", .active),
            (.thinking, "Thinking", .active),
            (.acting, "Acting", .active),
            (.speaking, "Speaking", .active),
            (.blocked, "Blocked", .blocked),
        ]
        for (mood, state, tone) in expected {
            XCTAssertEqual(menu.stateText(engine: connectedEngine(), mood: mood), state)
            XCTAssertEqual(menu.statusTone(engine: connectedEngine(), mood: mood), tone)
        }
        XCTAssertEqual(menu.statusTone(engine: online, mood: .acting), .cloud)

        // Master switch off wins over everything.
        menu.isActive = false
        XCTAssertEqual(menu.stateText(engine: connectedEngine(), mood: .blocked), "Paused")
        XCTAssertEqual(menu.statusTone(engine: connectedEngine(), mood: .blocked), .paused)
        XCTAssertFalse(menu.presentation(engine: connectedEngine(), mood: .idle).isActive)
    }

    // MARK: Privacy line, latency badge, model line

    func testLatencyEventDrivesBadgeModelNameAndTheUploadCounter() throws {
        var engine = connectedEngine()
        var menu = MenuBarViewModel()
        func send(_ event: IPCEvent) {
            engine.apply(event, now: t0)
            menu.apply(event, now: t0)
        }

        // Exactly what core/daemon.py emits (Python floats included).
        let wire = #"{"type":"latency","turn_id":"t_1","model":"distil-qwen35-2b-q8","offline":true,"ax_ms":22.4,"prefill_hidden_ms":138.0,"stt_ms":192.31,"llm_ms":108.6,"exec_ms":28.42,"tts_ttfb_ms":6.1,"total_post_release_ms":317.9,"redacted_pii_boxes":0}"#
        send(try NDJSONParser().parseLine(wire).get())

        var model = menu.presentation(engine: engine, mood: .idle)
        XCTAssertEqual(model.latencyBadge, "109 ms")
        XCTAssertEqual(model.latencyDetail, "Model 109 ms · Turn 318 ms")
        XCTAssertEqual(model.modelName, "Distil Qwen3.5 2B Q8")
        XCTAssertEqual(model.modelID, "distil-qwen35-2b-q8")
        XCTAssertEqual(model.privacyText, "Offline · 0 B uploaded")
        XCTAssertTrue(model.isPrivacyClean)

        // Online turn of unknown size: never claim 0 B.
        send(.latency(LatencyEvent(model: "", offline: false, llmMs: 0, totalPostReleaseMs: 900)))
        model = menu.presentation(engine: engine, mood: .idle)
        XCTAssertEqual(model.privacyText, "Online · cloud assist")
        XCTAssertFalse(model.isPrivacyClean)
        XCTAssertEqual(model.modelName, "Distil Qwen3.5 2B Q8", "an empty model field keeps the last known model")
        XCTAssertEqual(model.latencyBadge, "109 ms", "a turn without model time keeps the last model latency")
        XCTAssertEqual(model.latencyDetail, "Model 109 ms · Turn 900 ms")

        // Measured uploads add up across turns and stay in the status line after going back offline.
        send(.latency(LatencyEvent(offline: false, totalPostReleaseMs: 700, bytesUploaded: 1229)))
        XCTAssertEqual(menu.presentation(engine: engine, mood: .idle).privacyText, "Online · 1.2 KB uploaded")
        send(.latency(LatencyEvent(offline: true, totalPostReleaseMs: 300, bytesUploaded: 0)))
        model = menu.presentation(engine: engine, mood: .idle)
        XCTAssertEqual(model.privacyText, "Offline · 1.2 KB uploaded")
        XCTAssertFalse(model.isPrivacyClean)

        send(.telemetrySnapshot(TelemetrySnapshotEvent(bytesUploaded: 4096)))
        XCTAssertEqual(menu.sessionBytesUploaded, 4096)
        send(.telemetrySnapshot(TelemetrySnapshotEvent(bytesUploaded: 10)))
        XCTAssertEqual(menu.sessionBytesUploaded, 4096)

        // Before any latency event the badge falls back to the engine's first measured tool time.
        var early = connectedEngine()
        early.apply(tool("set_volume", turn: "t", ms: 14), now: t0)
        XCTAssertEqual(MenuBarViewModel().presentation(engine: early, mood: .acting).latencyBadge, "14 ms")
    }

    func testByteAndModelNameFormatting() {
        XCTAssertEqual(MenuBarViewModel.formatBytes(0), "0 B")
        XCTAssertEqual(MenuBarViewModel.formatBytes(-5), "0 B")
        XCTAssertEqual(MenuBarViewModel.formatBytes(1023), "1023 B")
        XCTAssertEqual(MenuBarViewModel.formatBytes(1024), "1.0 KB")
        XCTAssertEqual(MenuBarViewModel.formatBytes(1536), "1.5 KB")
        XCTAssertEqual(MenuBarViewModel.formatBytes(5 * 1024 * 1024), "5.0 MB")
        XCTAssertEqual(MenuBarViewModel.formatBytes(3 * 1024 * 1024 * 1024), "3.0 GB")

        XCTAssertEqual(MenuBarViewModel.displayModelName("distil-qwen35-2b-q4"), "Distil Qwen3.5 2B Q4")
        XCTAssertEqual(MenuBarViewModel.displayModelName("distil-qwen35-4b-q8-mlx"), "Distil Qwen3.5 4B Q8 MLX")
        XCTAssertEqual(MenuBarViewModel.displayModelName("qwen3-1.7b"), "Qwen3 1.7B")
        XCTAssertEqual(MenuBarViewModel.displayModelName("gemini-4-neon"), "Gemini 4 Neon")
        XCTAssertEqual(MenuBarViewModel.displayModelName("phi4_mini"), "Phi4 Mini")
        XCTAssertEqual(MenuBarViewModel.displayModelName(""), "Local model")
    }

    // MARK: Recent actions

    func testRecentActionsKeepTheLastFourNewestFirstWithExactMs() {
        var menu = MenuBarViewModel()
        let events: [IPCEvent] = [
            tool("system_toggle", turn: "t1", step: 1, args: ["target": .string("dark_mode"), "state": .string("on")], ms: 24),
            tool("set_volume", turn: "t1", step: 2, args: ["level": .int(25)], ms: 14),
            tool("start_timer", turn: "t1", step: 3, args: ["seconds": .int(300)], ms: 9),
            tool("arrange_window", turn: "t2", args: ["layout": .string("left_half")], ms: 21),
            tool("click", turn: "t3", ms: 22, detail: "Send"),
            tool("scroll", turn: "t4", args: ["direction": .string("down")], ms: 16),
        ]
        for (index, event) in events.enumerated() {
            menu.apply(event, now: t0.addingTimeInterval(Double(index)))
        }

        XCTAssertEqual(MenuBarViewModel.recentActionLimit, 4)
        XCTAssertEqual(menu.recentActions.map(\.label), ["Scroll ↓", "Clicking Send", "Snap Left Half", "Timer 5:00"])
        XCTAssertEqual(menu.recentActions.map(\.msText), ["16 ms", "22 ms", "21 ms", "9 ms"])
        XCTAssertEqual(menu.recentActions.map(\.tool), ["scroll", "click", "arrange_window", "start_timer"])
        XCTAssertEqual(menu.recentActions.map(\.symbol), ["chevron.down", "cursorarrow.click.2", "macwindow.on.rectangle", "timer"])
        XCTAssertEqual(menu.recentActions.first?.at, t0.addingTimeInterval(5))
        XCTAssertEqual(Set(menu.recentActions.map(\.id)).count, 4)
        XCTAssertEqual(menu.presentation(engine: connectedEngine(), mood: .idle).recentActions, menu.recentActions)
    }

    func testRunningStepUpdatesInPlaceAndSecurityBlocksJoinTheFeed() {
        var menu = MenuBarViewModel()

        // running -> ok for the same turn/step is one row, not two.
        menu.apply(tool("type_text", turn: "t9", status: "running", detail: "Message #hackathon"), now: t0)
        XCTAssertEqual(menu.recentActions.map(\.msText), ["…"])
        XCTAssertEqual(menu.recentActions.first?.outcome, .running)
        menu.apply(tool("click", turn: "t9", step: 2, ms: 20, detail: "Send"), now: t0.addingTimeInterval(0.5))
        menu.apply(tool("type_text", turn: "t9", ms: 31, detail: "Message #hackathon"), now: t0.addingTimeInterval(1))
        XCTAssertEqual(menu.recentActions.map(\.label), ["Clicking Send", "Typing in Message #hackathon"])
        XCTAssertEqual(menu.recentActions.map(\.msText), ["20 ms", "31 ms"])
        XCTAssertEqual(menu.recentActions.last?.outcome, .ok)

        // The same finished step replayed later (looping preview) moves to the top instead of duplicating.
        menu.apply(tool("type_text", turn: "t9", ms: 33, detail: "Message #hackathon"), now: t0.addingTimeInterval(30))
        XCTAssertEqual(menu.recentActions.map(\.msText), ["33 ms", "20 ms"])

        // A blocked prompt injection is an action worth showing; a non-blocking alert is not.
        menu.apply(.securityAlert(SecurityAlertEvent(turnId: "t9", rule: "ax_prompt_injection", summary: "poisoned invoice")), now: t0.addingTimeInterval(31))
        menu.apply(.securityAlert(SecurityAlertEvent(turnId: "t9", rule: "pii_notice", summary: "fyi", blocked: false)), now: t0.addingTimeInterval(32))
        XCTAssertEqual(menu.recentActions.count, 3)
        XCTAssertEqual(menu.recentActions.first?.label, "Blocked · Prompt Injection")
        XCTAssertEqual(menu.recentActions.first?.msText, "blocked")
        XCTAssertEqual(menu.recentActions.first?.outcome, .blocked)

        menu.apply(.securityAlert(SecurityAlertEvent(rule: "destructive_guard", summary: "rm -rf")), now: t0.addingTimeInterval(33))
        XCTAssertEqual(menu.recentActions.first?.label, "Blocked · Security Guard")

        // Denied and failed steps keep their own outcome; events without a turn id never collide.
        menu.apply(tool("quit_app", turn: "", args: ["app": .string("Slack")], status: "denied"), now: t0.addingTimeInterval(34))
        menu.apply(tool("quit_app", turn: "", args: ["app": .string("Slack")], status: "error", ms: 5), now: t0.addingTimeInterval(35))
        XCTAssertEqual(menu.recentActions.prefix(2).map(\.outcome), [.error, .denied])
        XCTAssertEqual(menu.recentActions.prefix(2).map(\.msText), ["5 ms", "denied"])
        XCTAssertEqual(menu.recentActions.count, 4)
    }

    func testMockPreviewFillsTheMenu() {
        var engine = ChoreographyEngine(screen: screen, connectionState: .mock, now: t0)
        var menu = MenuBarViewModel()
        var now = t0
        for step in MockChoreography().steps(for: screen) {
            now = now.addingTimeInterval(step.delayFromPrevious)
            engine.apply(step.event, now: now)
            menu.apply(step.event, now: now)
        }

        let model = menu.presentation(engine: engine, mood: .idle)
        XCTAssertEqual(model.stateText, "Ready")
        XCTAssertEqual(model.privacyText, "Offline · 0 B uploaded")
        XCTAssertEqual(model.latencyBadge, "148 ms")
        XCTAssertEqual(model.latencyDetail, "Model 148 ms · Turn 318 ms")
        XCTAssertEqual(model.recentActions.map(\.label), [
            "2 PII boxes redacted locally -> Gemini 4",
            "Blocked · Prompt Injection",
            "Scroll ↓",
            "Typing...",
        ])
        XCTAssertEqual(model.recentActions.map(\.msText), ["610 ms", "blocked", "16 ms", "31 ms"])
    }

    // MARK: Switches

    func testMasterSwitchMascotBubblesAndLightsOutDecideWhatIsOnScreen() {
        var menu = MenuBarViewModel()
        var engine = connectedEngine()

        XCTAssertTrue(menu.isOverlayVisible)
        XCTAssertTrue(menu.isMascotVisible(engine: engine))
        XCTAssertTrue(menu.areBubblesVisible(engine: engine))
        XCTAssertFalse(menu.isAnswerToastVisible(engine: engine), "the bubble carries answers while it is on")

        // ⌥⌘L: the curtain drops, the mascot goes dark with it, the cursor overlay keeps working.
        engine.toggleLightsOut()
        XCTAssertTrue(menu.isOverlayVisible)
        XCTAssertFalse(menu.isMascotVisible(engine: engine))
        XCTAssertFalse(menu.areBubblesVisible(engine: engine))
        XCTAssertTrue(menu.isAnswerToastVisible(engine: engine))
        engine.toggleLightsOut()
        XCTAssertTrue(menu.isMascotVisible(engine: engine), "⌥⌘L again restores the mascot")

        menu.speechBubblesEnabled = false
        XCTAssertTrue(menu.isMascotVisible(engine: engine))
        XCTAssertFalse(menu.areBubblesVisible(engine: engine))
        XCTAssertTrue(menu.isAnswerToastVisible(engine: engine))

        menu.speechBubblesEnabled = true
        menu.mascotEnabled = false
        XCTAssertFalse(menu.isMascotVisible(engine: engine))
        XCTAssertFalse(menu.areBubblesVisible(engine: engine))
        XCTAssertTrue(menu.isAnswerToastVisible(engine: engine))
        XCTAssertFalse(menu.presentation(engine: engine, mood: .idle).mascotEnabled)

        // Master switch off: nothing Bip draws stays on screen.
        menu.mascotEnabled = true
        menu.isActive = false
        XCTAssertFalse(menu.isOverlayVisible)
        XCTAssertFalse(menu.isMascotVisible(engine: engine))
        XCTAssertFalse(menu.areBubblesVisible(engine: engine))
        XCTAssertFalse(menu.isAnswerToastVisible(engine: engine))
    }

    func testCompanionLaunchFlagsAndEnvironmentSwitches() {
        // Defaults: companion UI on, legacy bottom-center HUD pill off.
        let defaults = LaunchConfig.parse(arguments: ["BipOverlay"])
        XCTAssertTrue(defaults.menuBarEnabled)
        XCTAssertTrue(defaults.mascotEnabled)
        XCTAssertTrue(defaults.speechBubblesEnabled)
        XCTAssertFalse(defaults.hudPillEnabled)
        XCTAssertNil(defaults.mascotRendererID)
        XCTAssertNil(defaults.snapshotDirectory)
        XCTAssertFalse(defaults.mockMode)

        let flags = LaunchConfig.parse(arguments: [
            "BipOverlay", "--mock-overlay", "--no-mascot", "--no-bubbles", "--no-menu-bar",
            "--mascot", "orbit", "--hud-pill", "--snapshot=/tmp/bip-shots",
        ])
        XCTAssertTrue(flags.mockMode, "--mock-overlay is an alias of --mock")
        XCTAssertFalse(flags.mascotEnabled)
        XCTAssertFalse(flags.speechBubblesEnabled)
        XCTAssertFalse(flags.menuBarEnabled)
        XCTAssertEqual(flags.mascotRendererID, "orbit")
        XCTAssertTrue(flags.hudPillEnabled)
        XCTAssertEqual(flags.snapshotDirectory, "/tmp/bip-shots")
        XCTAssertEqual(LaunchConfig.parse(arguments: ["BipOverlay", "--snapshot", "out"]).snapshotDirectory, "out")

        // Stage kill switches without touching the launcher script; an explicit flag still wins.
        let env = ["BIP_OVERLAY_MASCOT": "0", "BIP_OVERLAY_BUBBLES": "off", "BIP_OVERLAY_MENUBAR": "false",
                   "BIP_OVERLAY_HUD": "1", "BIP_OVERLAY_MASCOT_ID": "comet"]
        let fromEnv = LaunchConfig.parse(arguments: ["BipOverlay"], environment: env)
        XCTAssertFalse(fromEnv.mascotEnabled)
        XCTAssertFalse(fromEnv.speechBubblesEnabled)
        XCTAssertFalse(fromEnv.menuBarEnabled)
        XCTAssertTrue(fromEnv.hudPillEnabled)
        XCTAssertEqual(fromEnv.mascotRendererID, "comet")
        XCTAssertEqual(LaunchConfig.parse(arguments: ["BipOverlay", "--mascot=pixel"], environment: env).mascotRendererID, "pixel")
        XCTAssertTrue(LaunchConfig.parse(arguments: ["BipOverlay"], environment: ["BIP_OVERLAY_MASCOT": "maybe"]).mascotEnabled)
        // `BIP_MASCOT` is the short alias; the long name and an explicit flag still win; unset keeps the default.
        XCTAssertEqual(LaunchConfig.parse(arguments: ["BipOverlay"], environment: ["BIP_MASCOT": "loaf"]).mascotRendererID, "loaf")
        XCTAssertEqual(LaunchConfig.parse(arguments: ["BipOverlay"], environment: ["BIP_MASCOT": "loaf", "BIP_OVERLAY_MASCOT_ID": "dot"]).mascotRendererID, "dot")
        XCTAssertEqual(LaunchConfig.parse(arguments: ["BipOverlay", "--mascot", "switchback"], environment: ["BIP_MASCOT": "loaf"]).mascotRendererID, "switchback")
        XCTAssertNil(LaunchConfig.parse(arguments: ["BipOverlay"], environment: ["BIP_MASCOT": ""]).mascotRendererID)
        XCTAssertNil(LaunchConfig.parse(arguments: ["BipOverlay"], environment: [:]).mascotRendererID)

        for flag in ["--no-mascot", "--no-bubbles", "--no-menu-bar", "--mascot <id>", "--hud-pill", "--snapshot <dir>"] {
            XCTAssertTrue(LaunchConfig.usageText.contains(flag), "usage must document \(flag)")
        }
    }

    // MARK: Dashboard link

    func testDashboardLocatorFindsTheLocalStageDashboardNextToTheBinary() {
        let executable = "/Users/demo/bip/overlay/.build/arm64-apple-macosx/release/BipOverlay"
        let dashboard = "/Users/demo/bip/out/stage_dashboard.html"

        // Walks up from <root>/overlay/.build/<triple>/release to <root>.
        XCTAssertEqual(
            DashboardLocator.resolve(executablePath: executable, currentDirectory: "/tmp", environment: [:]) { $0 == dashboard },
            dashboard
        )

        // BIP_ROOT is tried first, the working directory last.
        let candidates = DashboardLocator.candidatePaths(
            executablePath: executable,
            currentDirectory: "/Users/demo/elsewhere",
            environment: ["BIP_ROOT": "/opt/bip"]
        )
        XCTAssertEqual(candidates.first, "/opt/bip/out/stage_dashboard.html")
        XCTAssertTrue(candidates.contains(dashboard))
        XCTAssertTrue(candidates.contains("/Users/demo/elsewhere/out/stage_dashboard.html"))
        XCTAssertEqual(Set(candidates).count, candidates.count)
        XCTAssertEqual(
            DashboardLocator.resolve(executablePath: executable, currentDirectory: "/tmp", environment: ["BIP_ROOT": "/opt/bip"]) { _ in true },
            "/opt/bip/out/stage_dashboard.html"
        )

        XCTAssertNil(DashboardLocator.resolve(executablePath: executable, currentDirectory: "/tmp", environment: [:]) { _ in false })
    }

    // MARK: Mascot Style Catalog & Switcher

    func testMascotCatalogResolvesDotAndSwitchbackWithDotAsDefault() {
        XCTAssertEqual(BipMascotCatalog.defaultID, "dot")
        XCTAssertEqual(BipMascotCatalog.userDefaultsKey, "BipMascotRendererID")
        XCTAssertEqual(BipMascotCatalog.switchableIDs, ["dot", "switchback"])

        let dot = BipMascotCatalog.resolve("dot")
        XCTAssertEqual(dot.id, "dot")
        XCTAssertEqual(dot.menuDisplayName, "Blue Dot")
        XCTAssertEqual(dot.displayName, "Bip (blue dot)")

        let switchback = BipMascotCatalog.resolve("switchback")
        XCTAssertEqual(switchback.id, "switchback")
        XCTAssertEqual(switchback.menuDisplayName, "Switchback")
        XCTAssertEqual(switchback.displayName, "Switchback")
        XCTAssertEqual(BipMascotCatalog.resolve("  SWITCHBACK "), switchback)

        // Unknown or nil IDs fall back to the default Blue Dot mascot.
        XCTAssertEqual(BipMascotCatalog.resolve(nil), dot)
        XCTAssertEqual(BipMascotCatalog.resolve("nonexistent"), dot)
        XCTAssertEqual(BipMascotCatalog.resolve("placeholder").id, "placeholder")
        XCTAssertEqual(BipMascotCatalog.resolve(" LOAF ").id, "loaf")
        XCTAssertEqual(BipMascotCatalog.defaultID, "dot")
        XCTAssertFalse(BipMascotCatalog.switchableIDs.contains("loaf"), "loaf is opt-in only, never in the style cycle")

        // Cycling alternates cleanly between dot and switchback.
        XCTAssertEqual(BipMascotCatalog.nextSwitchableID(after: "dot"), "switchback")
        XCTAssertEqual(BipMascotCatalog.nextSwitchableID(after: "switchback"), "dot")
        XCTAssertEqual(BipMascotCatalog.nextSwitchableID(after: "placeholder"), "dot")
        XCTAssertEqual(BipMascotCatalog.nextSwitchableID(after: "loaf"), "dot")
    }

    func testMascotStyleInitialIDPrefersCLIOverUserDefaultsAndFallsBackToDot() throws {
        let suite = "bip.mascot.test.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }

        // Default when neither CLI nor UserDefaults is set.
        XCTAssertEqual(BipMascotCatalog.initialID(launchConfigID: nil, defaults: defaults), "dot")

        // Saved UserDefaults wins when CLI did not force --mascot.
        defaults.set("switchback", forKey: BipMascotCatalog.userDefaultsKey)
        XCTAssertEqual(BipMascotCatalog.initialID(launchConfigID: nil, defaults: defaults), "switchback")

        // Explicit CLI --mascot always wins over UserDefaults.
        XCTAssertEqual(BipMascotCatalog.initialID(launchConfigID: "dot", defaults: defaults), "dot")
        defaults.set("dot", forKey: BipMascotCatalog.userDefaultsKey)
        XCTAssertEqual(BipMascotCatalog.initialID(launchConfigID: "switchback", defaults: defaults), "switchback")

        // Corrupt or unknown persisted value falls back to default ("dot").
        defaults.set("invalid_mascot", forKey: BipMascotCatalog.userDefaultsKey)
        XCTAssertEqual(BipMascotCatalog.initialID(launchConfigID: nil, defaults: defaults), "dot")
    }

    func testMenuBarViewModelCyclesMascotStyleAndUpdatesPresentation() {
        var menu = MenuBarViewModel()
        let engine = connectedEngine()

        XCTAssertEqual(menu.mascotRendererID, "dot")
        var presentation = menu.presentation(engine: engine, mood: .idle)
        XCTAssertEqual(presentation.mascotStyleID, "dot")
        XCTAssertEqual(presentation.mascotStyleName, "Blue Dot")

        XCTAssertEqual(menu.cycleMascotStyle(), "switchback")
        XCTAssertEqual(menu.mascotRendererID, "switchback")
        presentation = menu.presentation(engine: engine, mood: .idle)
        XCTAssertEqual(presentation.mascotStyleID, "switchback")
        XCTAssertEqual(presentation.mascotStyleName, "Switchback")

        XCTAssertEqual(menu.cycleMascotStyle(), "dot")
        presentation = menu.presentation(engine: engine, mood: .idle)
        XCTAssertEqual(presentation.mascotStyleID, "dot")
        XCTAssertEqual(presentation.mascotStyleName, "Blue Dot")

        let preset = MenuBarViewModel(mascotRendererID: "switchback").presentation(engine: engine, mood: .idle)
        XCTAssertEqual(preset.mascotStyleID, "switchback")
        XCTAssertEqual(preset.mascotStyleName, "Switchback")
    }
}
