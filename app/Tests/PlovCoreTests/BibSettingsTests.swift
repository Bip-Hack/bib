import Foundation
import PlovCore
import Testing

@Suite("BibSettings")
struct BibSettingsTests {
    @Test("Default settings are offline-first with Brain=Offline, Gemini 3.5 Flash default, and screen context OFF")
    func offlineFirstDefaults() {
        let defaults = BibSettings()
        #expect(defaults.brainMode == .offline)
        #expect(defaults.effectiveBrainMode == .offline)
        #expect(defaults.cloudBrainEnabled == false)
        #expect(defaults.allowScreenContextToCloud == false)
        #expect(defaults.cloudProvider == .gemini)
        #expect(defaults.cloudModel == "gemini-3.5-flash")
        #expect(defaults.localModelTier == .distil2B)
        #expect(defaults.placement == .notch)
        #expect(defaults.speakReplies == true)
        #expect(defaults.muteDuringRecording == true)
        #expect(defaults.approvalPolicy == .riskyOnly)
        #expect(defaults.dryRun == false)
        #expect(defaults.offlineOnly == false)
        #expect(defaults.tavilyEnabled == false)
        #expect(defaults.clickhouseMemoryEnabled == true)
    }

    @Test("UserDefaults persistence round-trips cleanly and never stores API keys")
    func userDefaultsRoundTrip() throws {
        let suiteName = "dev.plov.bib.tests.\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: suiteName))
        defer { defaults.removePersistentDomain(forName: suiteName) }

        var edited = BibSettings()
        edited.placement = .menuBarOnly
        edited.hotkeyBehavior = .toggle
        edited.language = .de
        edited.voiceVolume = 0.42
        edited.localModelTier = .thinking8B
        edited.cloudBrainEnabled = true
        edited.cloudProvider = .anthropic
        edited.cloudModel = "claude-opus-5-5"
        edited.roastLevel = .extraSpicy
        edited.approvalPolicy = .always
        edited.dryRun = true

        BibSettingsStorage.save(edited, to: defaults)
        let loaded = BibSettingsStorage.load(from: defaults)
        #expect(loaded == edited)

        let rawData = try #require(defaults.data(forKey: BibSettingsStorage.defaultsKey))
        let rawText = String(decoding: rawData, as: UTF8.self)
        #expect(!rawText.contains("apiKey"))
        #expect(!rawText.contains("api_key"))

        let reset = BibSettingsStorage.reset(in: defaults)
        #expect(reset == BibSettings())
    }

    @Test("Settings saved with the old 'always ask' default move to risky-only once; a later explicit choice is kept")
    func approvalPolicyMigratesOnce() throws {
        var old = BibSettings()
        old.approvalPolicy = .always
        var json = try #require(JSONSerialization.jsonObject(with: JSONEncoder().encode(old)) as? [String: Any])
        json.removeValue(forKey: "approvalPolicyRevision")
        let migrated = try JSONDecoder().decode(BibSettings.self, from: JSONSerialization.data(withJSONObject: json))
        #expect(migrated.approvalPolicy == .riskyOnly)

        var chosen = migrated
        chosen.approvalPolicy = .always
        let reloaded = try JSONDecoder().decode(BibSettings.self, from: JSONEncoder().encode(chosen))
        #expect(reloaded.approvalPolicy == .always)
    }

    @Test("Offline-only master switch disables Cloud Brain, Brain mode, and Tavily in engine payload")
    func offlineOnlyPayloadGuard() {
        var settings = BibSettings()
        settings.brainMode = .gemini
        settings.cloudBrainEnabled = true
        settings.tavilyEnabled = true
        settings.offlineOnly = true

        let payload = settings.toEnginePayload(networkOnline: true)
        #expect(payload.offline_only == true)
        #expect(payload.brain_mode == "offline")
        #expect(payload.cloud_enabled == false)
        #expect(payload.tavily_enabled == false)
    }

    @Test("Brain mode picker encodes Offline, Gemini, and Auto cleanly and migrates legacy settings")
    func brainModePayloadAndLegacyMigration() throws {
        var geminiSettings = BibSettings()
        geminiSettings.brainMode = .gemini
        geminiSettings.cloudProvider = .gemini
        geminiSettings.cloudModel = "gemini-3.5-flash"
        let gemPayload = geminiSettings.toEnginePayload(networkOnline: true)
        #expect(gemPayload.brain_mode == "gemini")
        #expect(gemPayload.cloud_enabled == true)
        #expect(gemPayload.cloud_provider == "gemini")
        #expect(gemPayload.cloud_model == "gemini-3.5-flash")

        var autoSettings = BibSettings()
        autoSettings.brainMode = .auto
        let autoPayload = autoSettings.toEnginePayload(networkOnline: true)
        #expect(autoPayload.brain_mode == "auto")
        #expect(autoPayload.cloud_enabled == true)

        // Legacy settings JSON without `brainMode` key: `cloudBrainEnabled: true` migrates to `.auto`.
        var legacy = BibSettings()
        legacy.cloudBrainEnabled = true
        var object = try #require(JSONSerialization.jsonObject(with: JSONEncoder().encode(legacy)) as? [String: Any])
        object.removeValue(forKey: "brainMode")
        let decoded = try JSONDecoder().decode(BibSettings.self, from: JSONSerialization.data(withJSONObject: object))
        #expect(decoded.brainMode == .auto)
        #expect(decoded.cloudBrainEnabled == true)
    }

    @Test("Cloud handoff state machine handles Wi-Fi drop and automatic online resume")
    func cloudHandoffLifecycle() {
        let s0 = BibCloudHandoffStateMachine.resolve(
            previous: .disabled,
            cloudEnabled: false,
            offlineOnly: false,
            hasAPIKey: false,
            isNetworkOnline: true
        )
        #expect(s0 == .disabled)

        let s1 = BibCloudHandoffStateMachine.resolve(
            previous: s0,
            cloudEnabled: true,
            offlineOnly: false,
            hasAPIKey: false,
            isNetworkOnline: true
        )
        #expect(s1 == .unconfigured)

        let s2 = BibCloudHandoffStateMachine.resolve(
            previous: s1,
            cloudEnabled: true,
            offlineOnly: false,
            hasAPIKey: true,
            isNetworkOnline: true
        )
        #expect(s2 == .cloudReady)

        // Wi-Fi drops -> automatic fallback to local.
        let s3 = BibCloudHandoffStateMachine.resolve(
            previous: s2,
            cloudEnabled: true,
            offlineOnly: false,
            hasAPIKey: true,
            isNetworkOnline: false
        )
        #expect(s3 == .offlineFallback)
        #expect(s3.isCloudAvailableNow == false)

        // Wi-Fi returns -> automatically resumes Cloud Brain.
        let s4 = BibCloudHandoffStateMachine.resolve(
            previous: s3,
            cloudEnabled: true,
            offlineOnly: false,
            hasAPIKey: true,
            isNetworkOnline: true
        )
        #expect(s4 == .resumedOnline)
        #expect(s4.isCloudAvailableNow == true)

        // Offline-only switch immediately disables cloud even when Wi-Fi is on.
        let s5 = BibCloudHandoffStateMachine.resolve(
            previous: s4,
            cloudEnabled: true,
            offlineOnly: true,
            hasAPIKey: true,
            isNetworkOnline: true
        )
        #expect(s5 == .disabled)
    }

    @Test("Settings saved before browser mode keep their values and gain browser defaults")
    func decodesOlderSettingsWithoutBrowserKeys() throws {
        var edited = BibSettings()
        edited.placement = .menuBarOnly
        edited.dryRun = true
        var object = try #require(JSONSerialization.jsonObject(with: JSONEncoder().encode(edited)) as? [String: Any])
        for key in ["browserModeEnabled", "browserProfileName", "browserProfileEmail"] {
            #expect(object.removeValue(forKey: key) != nil)
        }
        let decoded = try JSONDecoder().decode(BibSettings.self, from: JSONSerialization.data(withJSONObject: object))
        #expect(decoded.placement == .menuBarOnly)
        #expect(decoded.dryRun == true)
        #expect(decoded.browserModeEnabled == true)
        #expect(decoded.browserProfileName.isEmpty)
    }

    @Test("Browser mode settings reach the engine payload trimmed")
    func browserSettingsPayload() {
        var settings = BibSettings()
        settings.browserModeEnabled = false
        settings.browserProfileName = "  Ada Lovelace "
        settings.browserProfileEmail = "ada@example.com\n"
        let payload = settings.toEnginePayload(networkOnline: true)
        #expect(payload.browser_mode_enabled == false)
        #expect(payload.browser_profile_name == "Ada Lovelace")
        #expect(payload.browser_profile_email == "ada@example.com")
    }

    @Test("Hotkey combos format symbols and match key codes accurately")
    func hotkeyFormattingAndMatching() {
        #expect(BibHotkeyCombo.defaultPushToTalk.displayString == "⌥Space")
        #expect(BibHotkeyCombo.defaultCommandHUD.displayString == "⌥⌘P")
        #expect(BibHotkeyCombo.defaultDictation.displayString == "⌃⌥Space")
        #expect(BibHotkeyCombo.defaultCancel.displayString == "Esc")

        #expect(BibHotkeyCombo.defaultPushToTalk.matches(keyCode: 49, modifiers: [.option]))
        #expect(!BibHotkeyCombo.defaultPushToTalk.matches(keyCode: 49, modifiers: [.command]))
    }

    @Test("PlovEvent decodes online cloud answer and offline fallback handoff metadata")
    func plovEventCloudDecoding() throws {
        let onlineJSON = """
        {
          "type": "result",
          "state": "default",
          "beam": "done",
          "action": "answer",
          "text": "Raft uses a strong leader.",
          "model": "Claude Opus 5.5",
          "source_mode": "online",
          "source_label": "Online · Claude Opus 5.5",
          "cloud_used": true,
          "cloud_fallback": false,
          "cloud_provider": "gemini",
          "handoff_status": "cloud_online",
          "brain_mode": "gemini",
          "bytes_sent_cloud": 240,
          "latency_ms": 480
        }
        """
        let onlineEvent = try JSONDecoder().decode(PlovEvent.self, from: Data(onlineJSON.utf8))
        #expect(onlineEvent.sourceMode == "online")
        #expect(onlineEvent.sourceLabel == "Online · Claude Opus 5.5")
        #expect(onlineEvent.cloudUsed == true)
        #expect(onlineEvent.cloudFallback == false)
        #expect(onlineEvent.handoffStatus == "cloud_online")
        #expect(onlineEvent.brainMode == "gemini")
        #expect(onlineEvent.bytesSentCloud == 240)

        let fallbackJSON = """
        {
          "type": "result",
          "state": "default",
          "beam": "done",
          "action": "answer",
          "text": "Answered locally on Mac.",
          "model": "Qwen3.5-2B",
          "source_mode": "local",
          "source_label": "On this Mac · Qwen3.5-2B (Offline fallback)",
          "cloud_used": false,
          "cloud_fallback": true,
          "handoff_status": "offline_fallback",
          "bytes_sent_cloud": 0
        }
        """
        let fallbackEvent = try JSONDecoder().decode(PlovEvent.self, from: Data(fallbackJSON.utf8))
        #expect(fallbackEvent.sourceMode == "local")
        #expect(fallbackEvent.cloudUsed == false)
        #expect(fallbackEvent.cloudFallback == true)
        #expect(fallbackEvent.handoffStatus == "offline_fallback")
    }

    @Test("Base vs BIP compare is off by default and stays off for settings saved before it existed")
    func compareModeIsOptIn() throws {
        #expect(BibSettings().compareModeEnabled == false)
        let legacy = try JSONDecoder().decode(BibSettings.self, from: Data(#"{"spicyMode":false}"#.utf8))
        #expect(legacy.compareModeEnabled == false)
        #expect(legacy.spicyMode == false)
        var enabled = BibSettings()
        enabled.compareModeEnabled = true
        let roundTrip = try JSONDecoder().decode(BibSettings.self, from: JSONEncoder().encode(enabled))
        #expect(roundTrip.compareModeEnabled)
    }
}
