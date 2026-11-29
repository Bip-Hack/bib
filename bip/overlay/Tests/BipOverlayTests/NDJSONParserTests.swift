import BipOverlayCore
import Foundation
import XCTest

final class NDJSONParserTests: XCTestCase {
    private let parser = NDJSONParser()

    func testParsesAllNineContractEventTypes() throws {
        let lines: [(String, (IPCEvent) -> Bool)] = [
            (
                #"{"type":"status","state":"listening","offline":true,"wake_word_enabled":true,"audio_rms":0.38}"#,
                { event in
                    if case let .status(s) = event {
                        return s.state == .listening && s.offline && s.wakeWordEnabled && abs(s.audioRMS - 0.38) < 0.001
                    }
                    return false
                }
            ),
            (
                #"{"type":"transcript","turn_id":"t_42","text":"turn on dark mode and set volume to 25","is_final":true,"stt_ms":192}"#,
                { event in
                    if case let .transcript(t) = event {
                        return t.turnId == "t_42" && t.text.contains("dark mode") && t.isFinal && t.sttMs == 192
                    }
                    return false
                }
            ),
            (
                #"{"type":"tool_event","turn_id":"t_42","step":1,"tool":"click","args":{"ref":"e14"},"target_rect":{"x":412,"y":188,"w":96,"h":32},"status":"ok","ms":28,"detail":"Send"}"#,
                { event in
                    if case let .toolEvent(te) = event {
                        return te.tool == "click"
                            && te.args["ref"]?.stringValue == "e14"
                            && te.targetRect == RectPayload(x: 412, y: 188, w: 96, h: 32)
                            && te.ms == 28
                            && te.detail == "Send"
                    }
                    return false
                }
            ),
            (
                #"{"type":"latency","turn_id":"t_42","model":"distil-qwen35-2b-q4","offline":true,"ax_ms":22,"prefill_hidden_ms":138,"stt_ms":192,"llm_ms":178,"exec_ms":28,"tts_ttfb_ms":6,"total_post_release_ms":404}"#,
                { event in
                    if case let .latency(l) = event {
                        return l.model == "distil-qwen35-2b-q4" && l.offline && l.totalPostReleaseMs == 404 && l.ttsTtfbMs == 6
                    }
                    return false
                }
            ),
            (
                #"{"type":"confirm_request","action_id":"act_9f1a","turn_id":"t_42","risk":"DESTRUCTIVE","tool":"click","target_rect":{"x":412,"y":188,"w":96,"h":32},"summary":"Click 'Send' in Slack (#hackathon)","expires_ms":15000}"#,
                { event in
                    if case let .confirmRequest(c) = event {
                        return c.actionId == "act_9f1a" && c.risk == "DESTRUCTIVE" && c.expiresMs == 15_000
                    }
                    return false
                }
            ),
            (
                #"{"type":"security_alert","turn_id":"t_42","rule":"ax_prompt_injection","summary":"Quarantined untrusted instruction in node e18","blocked":true}"#,
                { event in
                    if case let .securityAlert(a) = event {
                        return a.rule == "ax_prompt_injection" && a.blocked && a.turnId == "t_42"
                    }
                    return false
                }
            ),
            (
                #"{"type":"timer_update","timer_id":"tm_1","label":"Demo","remaining_sec":300,"state":"running"}"#,
                { event in
                    if case let .timerUpdate(t) = event {
                        return t.timerId == "tm_1" && t.label == "Demo" && t.remainingSec == 300 && t.state == "running"
                    }
                    return false
                }
            ),
            (
                #"{"type":"answer_card","turn_id":"t_42","source":"tavily_cache","text":"On time.","cached_age_sec":14,"citations":[{"title":"BER","url":"https://ber.de","favicon":"https://ber.de/f.ico"}]}"#,
                { event in
                    if case let .answerCard(card) = event {
                        return card.source == "tavily_cache"
                            && card.text == "On time."
                            && card.cachedAgeSec == 14
                            && card.citations.count == 1
                            && card.citations[0].title == "BER"
                    }
                    return false
                }
            ),
            (
                #"{"type":"telemetry_snapshot","summary":[{"p50_ms":318}],"security_events":[{"rule":"ax_prompt_injection"}]}"#,
                { event in
                    if case let .telemetrySnapshot(snap) = event {
                        return snap.summary.count == 1 && snap.securityEvents.count == 1
                    }
                    return false
                }
            ),
        ]

        for (line, predicate) in lines {
            let result = parser.parseLine(line)
            switch result {
            case let .success(event):
                XCTAssertTrue(predicate(event), "Predicate failed for line: \(line)")
            case let .failure(error):
                XCTFail("Expected success for \(line), got error: \(error)")
            }
        }
    }

    func testParsesAdditiveVisualChoreographyFields() throws {
        let json = """
        {"type":"tool_event","turn_id":"t_99","step":2,"tool":"escalate","args":{"reason":"opaque_canvas"},"status":"ok","ms":512,"badge_text":"2 PII boxes redacted locally -> Gemini 4","visual_mode":"gemini_drag","drag_from":{"x":220,"y":400},"drag_to":{"x":780,"y":310},"redacted_pii_boxes":2}
        """

        let result = parser.parseLine(json)
        guard case let .success(.toolEvent(event)) = result else {
            return XCTFail("Expected toolEvent, got \(result)")
        }

        XCTAssertEqual(event.tool, "escalate")
        XCTAssertEqual(event.badgeText, "2 PII boxes redacted locally -> Gemini 4")
        XCTAssertEqual(event.visualMode, .geminiDrag)
        XCTAssertEqual(event.dragFrom, PointPayload(x: 220, y: 400))
        XCTAssertEqual(event.dragTo, PointPayload(x: 780, y: 310))
        XCTAssertEqual(event.redactedPIIBoxes, 2)
    }

    func testMalformedLinesAndPartialChunksAreResilient() {
        var decoder = NDJSONLineDecoder()

        let chunk1 = Data("{\"type\":\"status\",\"state\":\"acting\"".utf8)
        let chunk2 = Data(",\"offline\":true}\n{not-valid-json}\n{\"type\":\"unknown_evt\"}\n\r\n{\"type\":\"timer_update\",\"timer_id\":\"tm_2\",\"label\":\"Focus\",\"remaining_sec\":60,\"state\":\"running\"}\r\n".utf8)

        XCTAssertTrue(decoder.append(chunk1).isEmpty)
        let decoded = decoder.append(chunk2)

        XCTAssertEqual(decoded.count, 2)
        if case let .status(s) = decoded[0] {
            XCTAssertEqual(s.state, .acting)
            XCTAssertTrue(s.offline)
        } else {
            XCTFail("Expected status event first")
        }

        if case let .timerUpdate(t) = decoded[1] {
            XCTAssertEqual(t.timerId, "tm_2")
            XCTAssertEqual(t.remainingSec, 60)
        } else {
            XCTFail("Expected timerUpdate event second")
        }

        // Trailing unterminated valid line decoded via flush()
        _ = decoder.append(Data(#"{"type":"status","state":"idle","offline":true}"#.utf8))
        let flushed = decoder.flush()
        XCTAssertEqual(flushed.count, 1)
    }

    func testParseErrorsReturnedExplicitly() {
        XCTAssertEqual(parser.parseLine("   \n"), .failure(.emptyLine))
        XCTAssertEqual(parser.parseLine("{}"), .failure(.missingTypeField))
        XCTAssertEqual(parser.parseLine(#"{"type":"future_event"}"#), .failure(.unknownEventType("future_event")))
        if case .failure(.malformedJSON) = parser.parseLine("{broken") {
            // pass
        } else {
            XCTFail("Expected malformedJSON failure")
        }
    }

    func testParsesPythonFloatLatenciesAndRedactedPIIBoxes() {
        let toolLine = #"{"type":"tool_event","turn_id":"t_55","step":1,"tool":"set_volume","args":{"level":25},"status":"ok","ms":12.64,"badge_text":"Volume 25%","visual_mode":"badge"}"#
        guard case let .success(.toolEvent(te)) = parser.parseLine(toolLine) else {
            return XCTFail("Expected toolEvent with float ms to parse")
        }
        XCTAssertEqual(te.ms, 13)
        XCTAssertEqual(te.badgeText, "Volume 25%")

        let latencyLine = #"{"type":"latency","turn_id":"t_55","model":"distil-qwen35-2b-q4","offline":true,"ax_ms":18.4,"prefill_hidden_ms":112.7,"stt_ms":145.2,"llm_ms":162.8,"exec_ms":12.6,"tts_ttfb_ms":5.4,"total_post_release_ms":338.9,"redacted_pii_boxes":2,"bytes_uploaded":0}"#
        guard case let .success(.latency(lat)) = parser.parseLine(latencyLine) else {
            return XCTFail("Expected latency with float ms fields to parse")
        }
        XCTAssertEqual(lat.axMs, 18)
        XCTAssertEqual(lat.totalPostReleaseMs, 339)
        XCTAssertEqual(lat.ttsTtfbMs, 5)
        XCTAssertEqual(lat.redactedPIIBoxes, 2)
        XCTAssertEqual(lat.bytesUploaded, 0)
    }
}
