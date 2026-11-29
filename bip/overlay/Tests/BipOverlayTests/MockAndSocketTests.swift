import BipOverlayCore
import CoreGraphics
import Darwin
import Foundation
import XCTest

final class MockAndSocketTests: XCTestCase {
    func testMockChoreographyCoversAll7DistinctBeatsAndEffects() {
        let screen = ScreenGeometry(size: CGSize(width: 1440, height: 900))
        let mock = MockChoreography()
        let steps = mock.steps(for: screen)

        // All 7 beats present in non-decreasing order
        let beats = Set(steps.map(\.beat))
        XCTAssertEqual(beats, Set(1...7))
        for i in 1..<steps.count {
            XCTAssertGreaterThanOrEqual(steps[i].beat, steps[i - 1].beat)
        }

        // Realistic ~18s cycle duration (between 14s and 22s)
        let totalDuration = mock.totalDuration(for: screen)
        XCTAssertGreaterThanOrEqual(totalDuration, 14.0)
        XCTAssertLessThanOrEqual(totalDuration, 22.0)

        // Replay all steps through ChoreographyEngine and verify every visual effect appears
        var engine = ChoreographyEngine(screen: screen, connectionState: .mock, now: Date(timeIntervalSince1970: 1000))
        var cursorTime = Date(timeIntervalSince1970: 1000)

        var sawSemanticBadge = false
        var sawSnapZone = false
        var sawClickRipple = false
        var sawTypingFocus = false
        var sawScrollStream = false
        var sawCrimsonLock = false
        var sawGeminiDrag = false
        var sawAnswerCard = false
        var sawRunningTimer = false

        for step in steps {
            cursorTime = cursorTime.addingTimeInterval(step.delayFromPrevious)
            engine.apply(step.event, now: cursorTime)

            switch engine.activeEffect {
            case .semanticBadge: sawSemanticBadge = true
            case .snapZone: sawSnapZone = true
            case .clickRipple: sawClickRipple = true
            case .typingFocus: sawTypingFocus = true
            case .scrollStream: sawScrollStream = true
            case .crimsonLock: sawCrimsonLock = true
            case .geminiDrag: sawGeminiDrag = true
            case .geminiClick, .none: break
            }
            if engine.answerCard != nil { sawAnswerCard = true }
            if engine.activeTimer?.state == "running" { sawRunningTimer = true }
        }

        XCTAssertTrue(sawSemanticBadge, "Beat 1 must render semanticBadge")
        XCTAssertTrue(sawRunningTimer, "Beat 1 must start running timer")
        XCTAssertTrue(sawSnapZone, "Beat 2 must render snapZone")
        XCTAssertTrue(sawClickRipple, "Beat 3 must render clickRipple")
        XCTAssertTrue(sawTypingFocus, "Beat 4 must render typingFocus")
        XCTAssertTrue(sawScrollStream, "Beat 5 must render scrollStream")
        XCTAssertTrue(sawCrimsonLock, "Beat 6 must render crimsonLock")
        XCTAssertTrue(sawGeminiDrag, "Beat 7 must render geminiDrag")
        XCTAssertTrue(sawAnswerCard, "Beat 7 must render answerCard")
        XCTAssertEqual(engine.latestLatencyMs, 318)
        XCTAssertEqual(engine.totalPIIRedacted, 2)
    }

    func testLaunchConfigParsing() {
        let cfg = LaunchConfig.parse(arguments: [
            "BipOverlay",
            "--socket", "/tmp/test-bip.sock",
            "--mock",
            "--loop",
            "--lights-out",
        ])
        XCTAssertEqual(cfg.socketPath, "/tmp/test-bip.sock")
        XCTAssertTrue(cfg.mockMode)
        XCTAssertTrue(cfg.loopMock)
        XCTAssertTrue(cfg.lightsOutOnStart)
        XCTAssertFalse(cfg.showHelp)

        let eqCfg = LaunchConfig.parse(arguments: ["BipOverlay", "--socket=/tmp/alt.sock", "-h"])
        XCTAssertEqual(eqCfg.socketPath, "/tmp/alt.sock")
        XCTAssertTrue(eqCfg.showHelp)
    }

    func testUISocketClientReceivesNDJSONEventsOverUnixDomainSocket() async throws {
        // Short temp path under /tmp so sockaddr_un.sun_path never overflows 104 bytes
        let sockPath = "/tmp/bip_ov_\(UUID().uuidString.prefix(8)).sock"
        Darwin.unlink(sockPath)
        defer { Darwin.unlink(sockPath) }

        let serverFD = Darwin.socket(AF_UNIX, SOCK_STREAM, 0)
        XCTAssertGreaterThanOrEqual(serverFD, 0)
        defer { Darwin.close(serverFD) }

        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(sockPath.utf8)
        let maxLen = MemoryLayout.size(ofValue: addr.sun_path)
        withUnsafeMutablePointer(to: &addr.sun_path) { ptr in
            ptr.withMemoryRebound(to: UInt8.self, capacity: maxLen) { dest in
                dest.initialize(repeating: 0, count: maxLen)
                for (idx, b) in bytes.enumerated() {
                    dest[idx] = b
                }
            }
        }

        let bindResult = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                Darwin.bind(serverFD, sockPtr, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        XCTAssertEqual(bindResult, 0, "bind failed with errno \(errno)")
        XCTAssertEqual(Darwin.listen(serverFD, 2), 0)

        let serverTask = Task.detached {
            let clientFD = Darwin.accept(serverFD, nil, nil)
            guard clientFD >= 0 else { return }
            defer { Darwin.close(clientFD) }

            let payload = """
            {"type":"status","state":"acting","offline":true,"wake_word_enabled":true,"audio_rms":0.1}
            {"type":"tool_event","turn_id":"t_uds","step":1,"tool":"set_volume","args":{"level":25},"status":"ok","ms":12}
            """ + "\n"
            let data = Array(payload.utf8)
            _ = data.withUnsafeBytes { buf in
                Darwin.write(clientFD, buf.baseAddress, buf.count)
            }
        }

        let client = UISocketClient(socketPath: sockPath, initialBackoffSeconds: 0.05, maxBackoffSeconds: 0.1)
        var receivedEvents: [IPCEvent] = []
        var sawConnected = false

        for await item in client.events() {
            switch item {
            case .connected:
                sawConnected = true
            case let .event(ev):
                receivedEvents.append(ev)
                if receivedEvents.count >= 2 {
                    break
                }
            case .disconnected:
                break
            }
            if receivedEvents.count >= 2 {
                break
            }
        }

        await serverTask.value
        XCTAssertTrue(sawConnected)
        XCTAssertEqual(receivedEvents.count, 2)
        if case let .toolEvent(te) = receivedEvents[1] {
            XCTAssertEqual(te.tool, "set_volume")
            XCTAssertEqual(te.args["level"]?.intValue, 25)
        } else {
            XCTFail("Expected set_volume toolEvent")
        }
    }
}
