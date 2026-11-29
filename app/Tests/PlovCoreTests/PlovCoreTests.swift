import CoreGraphics
import Foundation
import PlovCore
import Testing

@Suite("PlovCore")
struct PlovCoreTests {
    @Test("Decodes engine WebSocket event with w/h target_rect")
    func decodesEngineEventShortRectKeys() throws {
        let payload = """
        {
          "state": "working",
          "beam": "active",
          "action": "click",
          "target_rect": { "x": 420, "y": 180, "w": 160, "h": 40 },
          "latency_ms": 239,
          "speech": "Clicking Search bar",
          "model": "qwen3.5-0.8b-distil"
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(payload.utf8))
        #expect(event.state == .working)
        #expect(event.beam == .active)
        #expect(event.action == "click")
        #expect(event.targetRect == TargetRect(x: 420, y: 180, width: 160, height: 40))
        #expect(event.latencyMs == 239)
        #expect(event.speech == "Clicking Search bar")
        #expect(event.model == "qwen3.5-0.8b-distil")
    }

    @Test("Decodes browser mode results with their online/offline source label")
    func decodesBrowserModeSourceLabel() throws {
        let payload = """
        {
          "type": "result",
          "state": "default",
          "beam": "done",
          "action": "browser_guide",
          "target_rect": { "x": 925, "y": 128, "w": 56, "h": 46 },
          "x": 953,
          "y": 151,
          "speech": "Gmail is open. Step 1: open the search options.",
          "text": "1. Open the search options.",
          "source_label": "Online · Safari",
          "model": "BIP Browser Mode"
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(payload.utf8))
        #expect(event.action == "browser_guide")
        #expect(event.sourceLabel == "Online · Safari")
        #expect(event.beam == .done)
        #expect(event.targetRect == TargetRect(x: 925, y: 128, width: 56, height: 46))
    }

    @Test("Synthesizes target rect from bare x/y coordinates and promotes base model to amber beam")
    func synthesizesPointRectAndBaseBeam() throws {
        let payload = """
        {
          "state": "working",
          "beam": "active",
          "x": 500,
          "y": 300,
          "latency_ms": 312.6,
          "model": "base-0.8b"
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(payload.utf8))
        #expect(event.beam == .base)
        #expect(event.latencyMs == 313)
        #expect(event.targetRect == TargetRect(x: 476, y: 276, width: 48, height: 48))
    }

    @Test("Maps CG top-left rects onto primary and stacked secondary screens")
    func mapsMultiScreenCoordinates() throws {
        // Primary display: 1728x1117 at (0, 0).
        let primaryFrame = CGRect(x: 0, y: 0, width: 1728, height: 1117)
        let primaryRect = CGRect(x: 100, y: 80, width: 200, height: 44)

        let mappedPrimary = try #require(
            ScreenCoordinateMapper.cgRectToOverlayLocal(
                primaryRect,
                screenFrame: primaryFrame,
                primaryScreenHeight: primaryFrame.height
            )
        )
        #expect(mappedPrimary == CGRect(x: 100, y: 80, width: 200, height: 44))

        // Secondary display placed directly to the right, 2560x1440 aligned at top (AppKit y = 1117 - 1440 = -323).
        let secondaryFrame = CGRect(x: 1728, y: -323, width: 2560, height: 1440)
        let secondaryRect = CGRect(x: 1900, y: 120, width: 140, height: 36)

        let mappedSecondary = try #require(
            ScreenCoordinateMapper.cgRectToOverlayLocal(
                secondaryRect,
                screenFrame: secondaryFrame,
                primaryScreenHeight: primaryFrame.height
            )
        )
        #expect(mappedSecondary == CGRect(x: 172, y: 120, width: 140, height: 36))

        // Should not render on primary screen when exclusively on secondary.
        #expect(
            ScreenCoordinateMapper.cgRectToOverlayLocal(
                secondaryRect,
                screenFrame: primaryFrame,
                primaryScreenHeight: primaryFrame.height
            ) == nil
        )
    }

    @Test("Decodes Contract v2 approval card event with AXPress delivery metadata")
    func decodesContractV2ApprovalEvent() throws {
        let payload = """
        {
          "state": "default",
          "beam": "active",
          "action": "click",
          "action_id": "act_abc1234567",
          "target_label": "Downloads",
          "app": "Finder",
          "target_rect": { "x": 120, "y": 240, "w": 180, "h": 28 },
          "window_rect": { "x": 40, "y": 60, "w": 960, "h": 640 },
          "latency_ms": 342.4,
          "ax_ms": 24.8,
          "llm_ms": 317.6,
          "speech": "Ready to press 'Downloads'.",
          "model": "Qwen3.5-2B-Q4_K_M",
          "risk": "safe",
          "requires_approval": true,
          "requires_confirmation": false,
          "delivery": "ax_press"
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(payload.utf8))
        #expect(event.actionId == "act_abc1234567")
        #expect(event.appName == "Finder")
        #expect(event.targetLabel == "Downloads")
        #expect(event.requiresApproval == true)
        #expect(event.requiresConfirmation == false)
        #expect(event.delivery == "ax_press")
        #expect(event.axMs == 25)
        #expect(event.llmMs == 318)
        #expect(event.latencyMs == 342)
        #expect(event.windowRect == TargetRect(x: 40, y: 60, width: 960, height: 640))
    }

    @Test("Decodes plain chat answer event and prefers text over placeholder speech")
    func decodesPlainChatAnswerEvent() throws {
        let payload = """
        {
          "state": "default",
          "beam": "done",
          "action": "answer",
          "prompt": "hey",
          "text": "Hey! How can I help you on your Mac today?",
          "speech": "Answering locally from screen context.",
          "latency_ms": 412.2,
          "model": "Qwen3.5-2B-Q4_K_M",
          "risk": "safe",
          "requires_approval": false
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(payload.utf8))
        #expect(event.action == "answer")
        #expect(event.prompt == "hey")
        #expect(event.text == "Hey! How can I help you on your Mac today?")
        #expect(event.speech == "Hey! How can I help you on your Mac today?")
        #expect(event.requiresApproval == false)
        #expect(event.targetRect == nil)
    }

    @Test("Decodes voice toggle and speaking state WebSocket event")
    func decodesVoiceStateEvent() throws {
        let payload = """
        {
          "type": "voice",
          "voice_enabled": true,
          "voice_mode": "auto",
          "voice_provider": "offline_phonon",
          "voice_speaking": true
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(payload.utf8))
        #expect(event.eventType == "voice")
        #expect(event.voiceEnabled == true)
        #expect(event.voiceMode == "auto")
        #expect(event.voiceProvider == "offline_phonon")
        #expect(event.voiceSpeaking == true)
    }

    @Test("Decodes Bib persona Spicy toggle and 2B/8B tier routing metadata")
    func decodesPersonaAndTierRoutingEvent() throws {
        let payload = """
        {
          "type": "persona",
          "spicy_mode": false,
          "persona_mode": "clean",
          "active_tier": "8B",
          "routed_tier": "8B",
          "filler_speech": "One sec, thinking this through."
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(payload.utf8))
        #expect(event.eventType == "persona")
        #expect(event.spicyMode == false)
        #expect(event.personaMode == "clean")
        #expect(event.activeTier == "8B")
        #expect(event.routedTier == "8B")
        #expect(event.fillerSpeech == "One sec, thinking this through.")
    }

    @Test("Decodes Base vs Bib comparison result and running scoreboard")
    func decodesBaseVsBibCompareEvent() throws {
        let payload = """
        {
          "type": "result",
          "state": "default",
          "beam": "active",
          "action": "point",
          "compare_mode": true,
          "trained_available": true,
          "trained_fallback_to_base": false,
          "comparison": {
            "round_id": "cmp_1234abcd",
            "prompt": "Export canvas as PNG",
            "app": "Figma",
            "trained_fallback_to_base": false,
            "base": {
              "side": "base",
              "label": "Base Qwen3.5-2B",
              "model": "Qwen3.5-2B-Q4_K_M",
              "action": "click",
              "target_id": 1,
              "target_label": "Cancel",
              "target_rect": { "x": 220, "y": 540, "w": 110, "h": 34 },
              "latency_ms": 342.4,
              "correct": false,
              "verdict_source": "auto_ax",
              "reason": "Picked 'Cancel' instead of 'Export PNG'"
            },
            "bib": {
              "side": "bib",
              "label": "BIP (Distil)",
              "model": "BIP-Qwen3.5-2B-Distil",
              "action": "point",
              "target_id": 2,
              "target_label": "Export PNG",
              "target_rect": { "x": 960, "y": 540, "w": 164, "h": 36 },
              "latency_ms": 184.2,
              "correct": true,
              "verdict_source": "auto_ax",
              "reason": "Matched 'Export PNG'"
            }
          },
          "compare_scoreboard": {
            "rounds": 3,
            "base_correct": 1,
            "base_incorrect": 2,
            "bib_correct": 3,
            "bib_incorrect": 0,
            "base_accuracy_pct": 33.3,
            "bib_accuracy_pct": 100.0,
            "base_avg_ms": 338,
            "bib_avg_ms": 182,
            "bib_wins": 2,
            "base_wins": 0,
            "ties": 1
          }
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(payload.utf8))
        #expect(event.compareMode == true)
        #expect(event.trainedAvailable == true)
        #expect(event.trainedFallbackToBase == false)
        let comp = try #require(event.comparison)
        #expect(comp.roundId == "cmp_1234abcd")
        #expect(comp.base.targetLabel == "Cancel")
        #expect(comp.base.correct == false)
        #expect(comp.base.latencyMs == 342)
        #expect(comp.base.targetRect == TargetRect(x: 220, y: 540, width: 110, height: 34))
        #expect(comp.bib.targetLabel == "Export PNG")
        #expect(comp.bib.correct == true)
        #expect(comp.bib.latencyMs == 184)
        #expect(comp.bib.targetRect == TargetRect(x: 960, y: 540, width: 164, height: 36))
        let sb = try #require(event.compareScoreboard)
        #expect(sb.rounds == 3)
        #expect(sb.baseCorrect == 1)
        #expect(sb.bibCorrect == 3)
        #expect(sb.bibWins == 2)
        #expect(sb.baseAvgMs == 338)
        #expect(sb.bibAvgMs == 182)
    }

    @Test("Decodes reel_progress wire payload with clamped progress and stage label")
    func decodesReelProgressEvent() throws {
        let payload = """
        {
          "type": "reel_progress",
          "state": "working",
          "beam": "active",
          "action": "make_reel",
          "progress": 0.64,
          "stage": "Whisper captions",
          "target_label": "Whisper captions 64%",
          "speech": "Extracting word timestamps locally"
        }
        """

        let event = try JSONDecoder().decode(PlovEvent.self, from: Data(payload.utf8))
        #expect(event.eventType == "reel_progress")
        #expect(event.state == .working)
        #expect(event.beam == .active)
        #expect(event.action == "make_reel")
        #expect(event.progress == 0.64)
        #expect(event.progressStage == "Whisper captions")
        #expect(event.speech == "Extracting word timestamps locally")
    }
}
