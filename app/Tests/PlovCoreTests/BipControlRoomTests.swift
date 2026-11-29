import Foundation
import PlovCore
import Testing

@Suite("Control room")
struct BipControlRoomTests {
    // MARK: Phase

    @Test("Safety hold beats approval, approval beats listening, work beats speech")
    func phasePriority() {
        func phase(
            hold: Bool = false, approval: Bool = false, beam: BeamMode = .idle, error: Bool = false,
            listening: Bool = false, working: Bool = false, speaking: Bool = false, paused: Bool = false
        ) -> BipRoomPhase {
            BipRoomPhase.resolve(
                hasSafetyHold: hold, hasPendingApproval: approval, beamMode: beam, isError: error,
                isListening: listening, isWorking: working, isSpeaking: speaking, isPaused: paused
            )
        }
        #expect(phase(hold: true, approval: true, listening: true) == .danger)
        #expect(phase(beam: .alert) == .danger)
        #expect(phase(beam: .alert, error: true) == .error)
        #expect(phase(approval: true, listening: true) == .approval)
        #expect(phase(listening: true, working: true) == .listening)
        #expect(phase(working: true, speaking: true) == .thinking)
        #expect(phase(speaking: true, paused: true) == .speaking)
        #expect(phase(paused: true) == .sleep)
        #expect(phase(beam: .done) == .done)
        #expect(phase() == .idle)
        #expect(BipRoomPhase.approval.label == "Waiting for you")
        #expect(BipRoomPhase.danger.label == "On hold")
    }

    @Test("Model names drop paths, .gguf and quant suffixes and format BIP Distil chips")
    func modelNames() {
        #expect(BipModelName.display("/models/Qwen3.5-2B-Q4_K_M.gguf") == "Qwen3.5-2B")
        #expect(BipModelName.display("Bib-Qwen3.5-2B-Distil") == "BIP 2B · Distil")
        #expect(BipModelName.display("BIP-Qwen3.5-2B-Distil") == "BIP 2B · Distil")
        #expect(BipModelName.display("bib-distil-4b-lora.gguf") == "BIP 4B · Distil")
        #expect(BipModelName.display("Qwen3.5-2B · Metal") == "Qwen3.5-2B")
        #expect(BipModelName.display(nil) == "")
    }

    // MARK: Stats

    @Test("Parses engine stats, flat or nested, and renames Bib to BIP")
    func parsesStats() {
        let flat = BipLocalStats.parse([
            "total_actions": 37, "actions_today": 12, "seconds_saved_today": 204,
            "saved_summary": "Bib saved you 3.4 min today", "online_actions": 2, "offline_actions": 35,
            "p50_ms": 231.4, "cloud_baseline_ms": 3000, "speedup_x": 12.96,
            "total_bytes_sent_cloud": 4210, "blocked_high_risk": 3, "engine": "chDB",
            "top_apps": [["app_name": "Figma", "actions": 14, "share_pct": 37.84, "top_action": "point"], ["app_name": ""]],
            "recent_actions": [["ts": "t", "app_name": "Safari", "prompt": "q", "action": "answer", "total_ms": 1840.4, "bytes_sent_cloud": 2105]]
        ])
        #expect(flat.isLive)
        #expect(flat.totalRuns == 37)
        #expect(flat.p50Ms == 231)
        #expect(flat.speedupX == 13.0)
        #expect(flat.cloudBytes == 4210)
        #expect(flat.blockedHighRisk == 3)
        #expect(flat.savedSummary == "BIP saved you 3.4 min today")
        #expect(flat.topApps == [BipAppUsage(appName: "Figma", actions: 14, sharePct: 37.8, topAction: "point")])
        #expect(flat.recentActions.first?.online == true)
        #expect(flat.recentActions.first?.totalMs == 1840)

        let nested = BipLocalStats.parse(["stats": ["total_actions": 0]])
        #expect(nested.p50Ms == 0)
        #expect(nested.speedupLabel == "–")
        #expect(nested.savedSummary == "Ready to save you time today")
        #expect(nested.cloudMs == BipLocalStats.cloudBaselineMs)
    }

    @Test("Offline estimate is honest: nothing measured means zero, never sample apps")
    func offlineEstimate() {
        let empty = BipLocalStats.estimate(samplesMs: [], blockedHighRisk: 0)
        #expect(empty.totalRuns == 0)
        #expect(empty.topApps.isEmpty)
        #expect(!empty.isLive)
        let some = BipLocalStats.estimate(samplesMs: [300, 200, 0, 250], blockedHighRisk: 1)
        #expect(some.totalRuns == 3)
        #expect(some.p50Ms == 250)
        #expect(some.speedupX == 12.0)
        #expect(some.blockedHighRisk == 1)
        #expect(BipLocalStats.median([1, 2, 3, 4]) == 3)
    }

    @Test("Formats bytes, milliseconds, saved time and bar widths")
    func formatting() {
        #expect(BipLocalStats.formatBytes(0) == "0 bytes")
        #expect(BipLocalStats.formatBytes(812) == "812 bytes")
        #expect(BipLocalStats.formatBytes(4210) == "4.1 KB")
        #expect(BipLocalStats.formatBytes(3 * 1024 * 1024) == "3.0 MB")
        #expect(BipLocalStats.millisecondsLabel(3000) == "3,000 ms")
        #expect(BipLocalStats.millisecondsLabel(0) == "–")
        #expect(BipLocalStats.savedSummary(actionsToday: 2, secondsSaved: 40) == "BIP saved you ~40s today")
        #expect(BipLocalStats.savedSummary(actionsToday: 5, secondsSaved: 120) == "BIP saved you 2 min today")
        #expect(BipLocalStats.savedSummary(actionsToday: 5, secondsSaved: 90) == "BIP saved you 1.5 min today")
        #expect(BipLocalStats(p50Ms: 300, cloudMs: 3000).localBarFraction == 0.1)
        #expect(BipLocalStats(p50Ms: 1, cloudMs: 3000).localBarFraction == 0.025)
        #expect(BipLocalStats(p50Ms: 9000, cloudMs: 3000).localBarFraction == 1)
    }

    // MARK: Safety hold

    @Test("Code entry keeps six digits, deletes, groups and requires an injected runtime hint")
    func safetyCode() {
        let fakeA = String(["9", "1", "4", "7", "3", "8"].joined())
        let fakeB = String(["5", "2", "0", "8", "1", "6"].joined())
        let zero6 = String(repeating: "0", count: 6)
        #expect(BipSafetyCode.sanitize("91a4 73-8 99") == fakeA)
        #expect(BipSafetyCode.press("4", on: "12") == "124")
        #expect(BipSafetyCode.press("del", on: "124") == "12")
        #expect(BipSafetyCode.press("7", on: fakeA) == fakeA)
        #expect(BipSafetyCode.grouped(fakeA) == "914 738")
        #expect(BipSafetyCode.grouped("9147") == "9147")
        #expect(!BipSafetyCode.matchesRuntimeHint(fakeA, hint: nil))
        #expect(!BipSafetyCode.matchesRuntimeHint(fakeA, hint: ""))
        #expect(BipSafetyCode.matchesRuntimeHint(fakeB, hint: fakeB))
        #expect(!BipSafetyCode.matchesRuntimeHint(zero6, hint: fakeB))
        #expect(!BipSafetyCode.matchesRuntimeHint("91473", hint: fakeA))
    }

    @Test("Finds the engine's sandbox code under any of its key names")
    func sandboxHint() {
        let injectedFake = String(["7", "3", "9", "1", "0", "4"].joined())
        let numericFake = 840_529
        #expect(BipSafetyCode.sandboxHint(from: ["sandbox_hint": injectedFake]) == injectedFake)
        #expect(BipSafetyCode.sandboxHint(from: ["demo_code": numericFake]) == String(numericFake))
        #expect(BipSafetyCode.sandboxHint(from: ["code": "12"]) == nil)
        #expect(BipSafetyCode.sandboxHint(from: ["request_id": "x"]) == nil)
    }

    @Test("Approval copy names the target and the verb")
    func approvalCopy() {
        #expect(BipApprovalCopy.title(targetLabel: "Export PDF") == "Press “Export PDF”?")
        #expect(BipApprovalCopy.title(targetLabel: "  ") == "Approve this step?")
        #expect(BipApprovalCopy.verb(for: "type") == "type into")
        #expect(BipApprovalCopy.verb(for: "click") == "press")
        #expect(
            BipApprovalCopy.subtitle(appName: "Finder", action: "click", targetLabel: "Downloads", speech: "Easy one.")
                == "Finder. BIP wants to press it for you. Easy one."
        )
        #expect(
            BipApprovalCopy.subtitle(appName: "Active App", action: "scroll", targetLabel: "", speech: "Ready to act.")
                == "BIP wants to scroll this for you."
        )
    }

    // MARK: Compare

    @Test("Faster factor shows only past 10 percent")
    func fasterFactor() {
        #expect(BipCompareMath.fasterFactor(baseMs: 342, bipMs: 184) == "1.9")
        #expect(BipCompareMath.fasterFactor(baseMs: 200, bipMs: 190) == nil)
        #expect(BipCompareMath.fasterFactor(baseMs: 200, bipMs: 0) == nil)
    }

    @Test("Flipping a verdict keeps the scoreboard consistent and is idempotent")
    func verdictOverride() {
        let round = CompareResult(
            roundId: "r1", prompt: "p",
            base: CompareSideResult(side: "base", label: "Base", model: "m", action: "click", correct: false),
            bib: CompareSideResult(side: "bib", label: "BIP", model: "m", action: "point", correct: true)
        )
        let board = CompareScoreboard(rounds: 2, baseCorrect: 1, baseIncorrect: 1, bibCorrect: 2, bibIncorrect: 0)
        let (flipped, newBoard) = BipCompareMath.overriding(round, scoreboard: board, side: "base", correct: true)
        #expect(flipped.base.correct)
        #expect(flipped.base.verdictSource == "user_override")
        #expect(newBoard.baseCorrect == 2)
        #expect(newBoard.baseIncorrect == 0)
        #expect(newBoard.baseAccuracyPct == 100)
        let (same, sameBoard) = BipCompareMath.overriding(round, scoreboard: board, side: "bib", correct: true)
        #expect(same == round)
        #expect(sameBoard == board)
    }

    // MARK: Conversation log

    @Test("Log mirrors turns by id: streams update in place, echoes collapse, cap holds")
    func conversationLog() {
        let user = BibPanelTurn(role: .user, text: "Where is export?")
        var answer = BibPanelTurn(role: .bib, text: "Top")
        var log = BipConversationLog.merge([], with: [user, answer])
        #expect(log.map(\.text) == ["Where is export?", "Top"])

        answer.text = "Top right."
        log = BipConversationLog.merge(log, with: [user, answer])
        #expect(log.count == 2)
        #expect(log.last?.text == "Top right.")

        // The panel resetting (no turns) never wipes the room's log.
        log = BipConversationLog.merge(log, with: [])
        #expect(log.count == 2)

        // An empty live bubble never shows; it disappears once it is emptied.
        let live = BibPanelTurn(role: .user, text: "")
        #expect(BipConversationLog.merge(log, with: [live]).count == 2)

        let echo = BibPanelTurn(role: .bib, text: "Top right.")
        #expect(BipConversationLog.merge(log, with: [echo]).count == 2)

        let many = (0..<60).map { BibPanelTurn(role: $0.isMultiple(of: 2) ? .user : .bib, text: "line \($0)") }
        #expect(BipConversationLog.merge([], with: many).count == BipConversationLog.maxTurns)
    }

    @Test("Earlier is everything before the latest question")
    func earlierTurns() {
        let log = [
            BipRoomTurn(speaker: .you, text: "a"), BipRoomTurn(speaker: .bip, text: "b"),
            BipRoomTurn(speaker: .you, text: "c"), BipRoomTurn(speaker: .bip, text: "d")
        ]
        #expect(BipConversationLog.earlier(log).map(\.text) == ["a", "b"])
        #expect(BipConversationLog.latestQuestion(log)?.text == "c")
        let bipOnly = [BipRoomTurn(speaker: .bip, text: "hi")]
        #expect(BipConversationLog.earlier(bipOnly).count == 1)
        #expect(BipConversationLog.latestQuestion(bipOnly) == nil)
    }

    // MARK: Offline preview & sources

    @Test("Offline, only destructive asks raise the preview hold")
    func offlineRisk() {
        #expect(BipOfflinePreview.isRisky("Delete old build artifacts and empty Trash"))
        #expect(BipOfflinePreview.isRisky("Pay the invoice"))
        #expect(!BipOfflinePreview.isRisky("Highlight the Export PNG button"))
        #expect(BipOfflinePreview.holdReason(for: "Transfer 200 EUR").contains("money"))
        #expect(BipTryPrompt.all.count == 4)
        #expect(BipTryPrompt.all.contains { BipOfflinePreview.isRisky($0.prompt) })
    }

    @Test("Events carry Tavily sources; only http(s) links open")
    func researchSources() throws {
        let json = """
        {"type":"result","state":"default","beam":"done","action":"answer","bytes_sent_cloud":2105.4,
         "search_sources":[{"title":"Final","url":"https://en.wikipedia.org/wiki/X"},{"title":"Bad","url":"javascript:alert(1)","domain":"evil"}]}
        """
        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(json.utf8))
        #expect(event.searchSources.count == 2)
        #expect(event.searchSources[0].domain == "en.wikipedia.org")
        #expect(event.searchSources[0].safeURL != nil)
        #expect(event.searchSources[1].safeURL == nil)
        #expect(event.bytesSentCloud == 2105)

        let local = try JSONDecoder().decode(PlovEvent.self, from: Data(#"{"type":"result","action":"answer"}"#.utf8))
        #expect(local.searchSources.isEmpty)
    }
}
