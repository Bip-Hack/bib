import Foundation
import PlovCore
import Testing

@Suite("BipMood")
struct BipMoodTests {
    @Test("Safety hold outranks every other mood")
    func dangerWins() {
        #expect(BipMood.resolve(buddyState: .working, beamMode: .alert, isVoiceListening: true) == .danger)
        #expect(
            BipMood.resolve(
                buddyState: .default,
                beamMode: .active,
                hasPendingApproval: true,
                approvalRequiresConfirmation: true
            ) == .danger
        )
    }

    @Test("Plain approval, listening, done, paused resolve to their eye states")
    func primaryStates() {
        #expect(BipMood.resolve(buddyState: .default, beamMode: .active, hasPendingApproval: true) == .approval)
        #expect(BipMood.resolve(buddyState: .default, beamMode: .idle, isVoiceListening: true) == .listening)
        #expect(BipMood.resolve(buddyState: .default, beamMode: .done) == .happy)
        #expect(BipMood.resolve(buddyState: .default, beamMode: .idle, isPaused: true) == .sleeping)
        #expect(BipMood.resolve(buddyState: .default, beamMode: .idle) == .idle)
    }

    @Test("Targets point, speech speaks, work thinks")
    func activityStates() {
        #expect(BipMood.resolve(buddyState: .working, beamMode: .active, action: "AXButton · Search", hasTarget: true) == .pointing)
        #expect(BipMood.resolve(buddyState: .default, beamMode: .idle, isVoiceSpeaking: true) == .speaking)
        #expect(BipMood.resolve(buddyState: .working, beamMode: .idle) == .thinking)
        #expect(BipMood.resolve(buddyState: .default, beamMode: .idle, isSubmitting: true) == .thinking)
    }

    @Test("Eye theme defaults to Porcelain and round-trips through UserDefaults")
    func eyeThemePersistence() throws {
        let suiteName = "bip.tests.\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: suiteName))
        defer { defaults.removePersistentDomain(forName: suiteName) }

        #expect(BipEyeTheme.load(from: defaults) == .porcelain)
        BipEyeTheme.ember.save(to: defaults)
        #expect(BipEyeTheme.load(from: defaults) == .ember)
        // Retired or unknown values fall back to the default instead of failing.
        defaults.set("pearl", forKey: BipEyeTheme.defaultsKey)
        #expect(BipEyeTheme.load(from: defaults) == .porcelain)
    }
}
