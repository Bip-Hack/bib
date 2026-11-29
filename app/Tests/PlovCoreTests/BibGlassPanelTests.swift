import CoreGraphics
import Foundation
import PlovCore
import Testing

@Suite("BibGlassPanel")
struct BibGlassPanelTests {
    @Test("Tokens keep trailing whitespace so their concatenation is the original text")
    func tokensRoundTrip() {
        let text = "The planets orbit\n\nthe Sun  at 1 AU."
        let tokens = BibTextReveal.tokens(of: text)
        #expect(tokens.joined() == text)
        #expect(tokens.first == "The ")
        #expect(tokens.count == 8)
        #expect(BibTextReveal.tokens(of: "").isEmpty)
    }

    @Test("Streaming keeps earlier reveal times and spaces bursts by the word interval")
    func revealScheduleIsStableWhileStreaming() {
        var reveal = BibTextReveal(wordInterval: 0.03, fadeDuration: 0.2)
        reveal.update(tokenCount: 3, now: 10.0)
        let initial = reveal.revealTimes
        #expect(zip(initial, [10.0, 10.03, 10.06]).allSatisfy { abs($0 - $1) < 1e-9 })

        // A burst of 4 more tokens arriving slightly later queues behind the cascade.
        reveal.update(tokenCount: 7, now: 10.04)
        #expect(Array(reveal.revealTimes.prefix(3)) == initial)
        #expect(abs(reveal.revealTimes[3] - 10.09) < 1e-9)
        #expect(abs(reveal.revealTimes[6] - 10.18) < 1e-9)

        // Tokens arriving after a pause start right away.
        reveal.update(tokenCount: 8, now: 20.0)
        #expect(reveal.revealTimes[7] == 20.0)
        #expect(abs(reveal.completionTime - 20.2) < 1e-9)
    }

    @Test("Opacity eases from 0 to 1 over the fade and handles out-of-range tokens")
    func revealOpacity() {
        var reveal = BibTextReveal(wordInterval: 0.03, fadeDuration: 0.2)
        reveal.update(tokenCount: 1, now: 5.0)
        #expect(reveal.opacity(forToken: 0, at: 4.9) == 0)
        #expect(abs(reveal.opacity(forToken: 0, at: 5.1) - 0.5) < 1e-9)
        #expect(reveal.opacity(forToken: 0, at: 5.3) == 1)
        #expect(reveal.opacity(forToken: 3, at: 99) == 0)
        #expect(reveal.isRevealing(at: 5.1))
        #expect(!reveal.isRevealing(at: 5.21))

        reveal.revealImmediately(tokenCount: 4)
        #expect(reveal.opacity(forToken: 3, at: 0) == 1)
        #expect(!reveal.isRevealing(at: 0))
    }

    @Test("Shrinking text trims the schedule")
    func revealShrinks() {
        var reveal = BibTextReveal()
        reveal.update(tokenCount: 5, now: 1)
        reveal.update(tokenCount: 2, now: 2)
        #expect(reveal.revealTimes.count == 2)
    }

    @Test("Phase priority: listening, approval, speaking, thinking, error, answering, ready")
    func phaseResolution() {
        func resolve(
            listening: Bool = false, awaiting: Bool = false, speaking: Bool = false,
            approval: Bool = false, error: Bool = false, turns: Bool = false
        ) -> BibPanelPhase {
            BibPanelPhase.resolve(
                isListening: listening, isAwaitingAnswer: awaiting, isSpeaking: speaking,
                hasPendingApproval: approval, hasError: error, isRevealing: false, hasTurns: turns
            )
        }
        #expect(resolve() == .ready)
        #expect(resolve(turns: true) == .answering)
        #expect(resolve(error: true, turns: true) == .error)
        #expect(resolve(awaiting: true, error: true) == .thinking)
        #expect(resolve(awaiting: true, speaking: true) == .speaking)
        #expect(resolve(speaking: true, approval: true) == .approval)
        #expect(resolve(listening: true, speaking: true, approval: true) == .listening)

        #expect(BibPanelPhase.listening.showsWaveform)
        #expect(BibPanelPhase.speaking.showsWaveform)
        #expect(BibPanelPhase.thinking.showsWaveform)
        #expect(!BibPanelPhase.ready.showsWaveform)
        #expect(!BibPanelPhase.approval.showsWaveform)
    }

    @Test("Waveform is bounded, deterministic, calmer at the corners, and louder with energy")
    func waveformSamples() {
        let quiet = BibWaveform.samples(count: 64, time: 3.2, energy: 0.0, mode: .listening)
        let loud = BibWaveform.samples(count: 64, time: 3.2, energy: 1.0, mode: .listening)
        #expect(quiet.count == 64)
        #expect(loud.allSatisfy { $0 >= 0 && $0 <= 1 })
        #expect(loud.reduce(0, +) > quiet.reduce(0, +) * 3)
        #expect(loud == BibWaveform.samples(count: 64, time: 3.2, energy: 1.0, mode: .listening))

        // Average over time: the edges stay lower than the middle.
        var edge = 0.0
        var middle = 0.0
        for step in 0..<200 {
            let samples = BibWaveform.samples(count: 65, time: Double(step) * 0.05, energy: 1, mode: .speaking)
            edge += samples[0] + samples[64]
            middle += samples[31] + samples[33]
        }
        #expect(middle > edge * 1.5)

        #expect(BibWaveform.samples(count: 0, time: 0, energy: 1, mode: .thinking).isEmpty)
        #expect(BibWaveform.samples(count: 8, time: 1, energy: .nan, mode: .thinking).allSatisfy { $0.isFinite })
        for step in 0..<100 {
            let value = BibWaveform.speechEnvelope(at: Double(step) * 0.037)
            #expect(value >= 0 && value <= 1)
        }
    }

    @Test("Level smoother attacks fast, releases slowly and decays when stale")
    func levelSmoother() {
        var smoother = BibLevelSmoother()
        smoother.push(rms: 0.2)
        let afterAttack = smoother.value
        #expect(afterAttack > 0.5)
        smoother.push(rms: 0.0)
        #expect(smoother.value > afterAttack * 0.8)
        #expect(smoother.decayed(secondsSinceLastPush: 0.05) == smoother.value)
        #expect(smoother.decayed(secondsSinceLastPush: 1.0) < smoother.value * 0.01)
        #expect(BibLevelSmoother.normalized(rms: .infinity) == 0)
        #expect(BibLevelSmoother.normalized(rms: 0.001) == 0)
        #expect(BibLevelSmoother.normalized(rms: 1.0) == 1)
    }

    @Test("Panel geometry: clamps height, keeps a minimum, and hangs under the visible top")
    func panelMetrics() {
        let metrics = BibGlassPanelMetrics()
        let chrome = metrics.headerHeight + metrics.footerHeight
        #expect(metrics.conversationHeight(contentHeight: 10, isExpanded: false, visibleScreenHeight: 1000) == metrics.minConversationHeight)
        #expect(metrics.conversationHeight(contentHeight: 300, isExpanded: false, visibleScreenHeight: 1000) == chrome + 300)
        #expect(metrics.conversationHeight(contentHeight: 5000, isExpanded: false, visibleScreenHeight: 1000) == metrics.compactMaxHeight)
        #expect(metrics.conversationHeight(contentHeight: 5000, isExpanded: true, visibleScreenHeight: 1000) == metrics.expandedMaxHeight)
        // Small screens cap the panel below the visible height.
        let small = metrics.conversationHeight(contentHeight: 5000, isExpanded: true, visibleScreenHeight: 600)
        #expect(small < 600)
        #expect(metrics.conversationHeight(contentHeight: .nan, isExpanded: false, visibleScreenHeight: 900) == metrics.minConversationHeight)

        let visible = CGRect(x: 0, y: 0, width: 1920, height: 1055)
        let frame = metrics.windowFrame(visibleFrame: visible)
        #expect(abs(frame.midX - visible.midX) <= 1)
        // Panel top (window top minus margin) sits `topGap` below the visible top.
        #expect(abs((frame.maxY - metrics.windowMargin) - (visible.maxY - metrics.topGap)) <= 1)
        #expect(frame.width == metrics.expandedWidth + metrics.windowMargin * 2)
    }

    @Test("Answer cleanup strips Markdown emphasis")
    func answerCleanup() {
        #expect(BibAnswerText.clean("  **Mercury** is `0.39` AU  ") == "Mercury is 0.39 AU")
    }
}

@Suite("BibAnswerText")
struct BibAnswerTextTests {
    @Test("Latency label never uses locale grouping")
    func latencyLabel() {
        #expect(BibAnswerText.latencyLabel(milliseconds: 412) == "412 ms")
        #expect(BibAnswerText.latencyLabel(milliseconds: 1656) == "1.7 s")
        #expect(BibAnswerText.latencyLabel(milliseconds: 999) == "999 ms")
        #expect(BibAnswerText.latencyLabel(milliseconds: 1000) == "1.0 s")
        #expect(BibAnswerText.latencyLabel(milliseconds: -5) == "0 ms")
    }
}

@Suite("BibCommandRouting")
struct BibCommandRoutingTests {
    @Test("Notch UI never routes simple launch or single-step commands to 8B walkthrough")
    func simpleCommandsBypassTeachWalkthrough() {
        let simplePrompts = [
            "open spotify",
            "open safari",
            "switch to finder",
            "open final cut",
            "launch vs code",
            "start premiere",
            "go to chrome",
            "open up Spotify",
            "fire up Final Cut Pro",
            "boot up Xcode",
            "bring up Terminal",
            "pull up Slack",
            "activate Safari",
            "focus Finder",
            "jump to Obsidian",
            "opne spotfy",
            "lauch safri",
            "swich to finer",
            "open chorme",
            "open vscdoe",
            "Hey Bib, open Spotify please",
            "BIP switch to Finder",
            "öffne Spotify",
            "öffne den Taschenrechner",
            "Taschenrechner öffnen",
            "Kannst du bitte den Taschenrechner öffnen?",
            "wechsle zum Finder",
            "open settings",
            "open calc",
            "starte Safari",
            "wechsle zu Finder",
            "geh zu Chrome",
            "click Export",
            "scroll down",
            "press cmd+k",
            "undo",
            "hey",
        ]
        for prompt in simplePrompts {
            #expect(BibCommandRouting.isSimpleCommand(prompt), "Expected simple command: \(prompt)")
            #expect(BibCommandRouting.effectiveTeachMode(for: prompt, isTeachModeEnabled: true) == nil)
            #expect(BibCommandRouting.effectiveTeachMode(for: prompt, isTeachModeEnabled: false) == nil)
        }
    }

    @Test("Genuine walkthrough questions and multi-step chains preserve Teach Mode")
    func walkthroughPromptsKeepTeachModeWhenEnabled() {
        let walkthroughs = [
            "How do I export this document as PDF?",
            "Walk me through changing my wallpaper",
            "Show me how to create a filter",
            "Open File then Export as PDF then Save",
            "Zeig mir wie ich das als PDF exportiere",
        ]
        for prompt in walkthroughs {
            #expect(!BibCommandRouting.isSimpleCommand(prompt), "Expected walkthrough prompt: \(prompt)")
            #expect(BibCommandRouting.effectiveTeachMode(for: prompt, isTeachModeEnabled: true) == true)
            #expect(BibCommandRouting.effectiveTeachMode(for: prompt, isTeachModeEnabled: false) == nil)
        }
    }

    @Test("PlovEvent and PlanPreview support explicit open_app action")
    func openAppEventAndPlanPreview() throws {
        let json = """
        {"type":"result","state":"default","beam":"done","action":"open_app","app":"Spotify","text":"Spotify","speech":"Opened Spotify.","executed":true,"not_installed":false,"latency_ms":18}
        """
        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(json.utf8))
        #expect(event.action == "open_app")
        #expect(event.executed == true)
        #expect(event.notInstalled == false)
        #expect(event.speech == "Opened Spotify.")

        let plan = PlanPreview.build(
            action: "open_app",
            targetLabel: "Spotify",
            appName: "Spotify",
            text: "Spotify",
            keys: nil,
            query: nil,
            risk: "safe",
            requiresConfirmation: false,
            safetyReason: nil
        )
        #expect(plan.headline == "I'll open Spotify")
        #expect(plan.isSerious == false)
    }
}
