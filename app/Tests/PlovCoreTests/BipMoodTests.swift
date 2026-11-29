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

@Suite("NotchAnswerLayout")
struct NotchAnswerLayoutTests {
    @Test("Short replies fit in the notch, long ones go to the panel")
    func fitRule() {
        #expect(NotchAnswerLayout.fits("Not much, just keeping your screen company. What's up with you?"))
        #expect(!NotchAnswerLayout.fits(String(repeating: "This is a long answer that keeps going. ", count: 8)))
        #expect(!NotchAnswerLayout.fits("One\nTwo\nThree\nFour\nFive"))
        #expect(!NotchAnswerLayout.fits("   "))
    }

    @Test("Notch answer height follows the text and stays bounded")
    func depthFollowsText() {
        let one = NotchAnswerLayout.depth(for: "Hi.", headerBand: 32)
        let three = NotchAnswerLayout.depth(for: String(repeating: "word ", count: 30), headerBand: 32)
        #expect(one < three)
        #expect(three <= 32 + CGFloat(NotchAnswerLayout.maxLines) * NotchAnswerLayout.lineHeight + 60)
        #expect(NotchAnswerLayout.depth(for: "Hi.", headerBand: 0) >= 30)
    }
}

@Suite("Notch wings")
struct NotchWingTests {
    /// MacBook Air 15": the camera cutout is about 200 pt wide.
    private let air15 = HardwareCutout(width: 200, height: 32)

    @Test("Wing content never reaches the camera cutout", arguments: [
        NotchPresentation.folded, .peek, .stage, .open
    ])
    func wingsClearCutout(presentation: NotchPresentation) {
        let body = NotchLayout.bodySize(edge: .top, presentation: presentation, cutout: air15)
        let wings = NotchLayout.wingMetrics(bodyLength: body.length, cutoutWidth: air15.width)
        let wing = (body.length - air15.width) / 2
        #expect(wings.outerInset + wings.contentWidth + wings.cutoutClearance == wing)
        #expect(wings.cutoutClearance >= 10)
    }

    @Test("Each wing has room for what it shows")
    func wingsFitTheirContent() {
        func content(_ presentation: NotchPresentation) -> CGFloat {
            let body = NotchLayout.bodySize(edge: .top, presentation: presentation, cutout: air15)
            return NotchLayout.wingMetrics(bodyLength: body.length, cutoutWidth: air15.width).contentWidth
        }
        #expect(content(.folded) >= 24)   // small eyes / status dot
        #expect(content(.peek) >= 76)     // eyes + "BIP", keycap
        #expect(content(.stage) >= 62)    // listening eyes, live indicator
    }
}
