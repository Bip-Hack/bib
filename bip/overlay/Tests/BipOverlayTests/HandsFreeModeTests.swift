import BipOverlayCore
import CoreGraphics
import Darwin
import Foundation
import XCTest

final class HandsFreeModeTests: XCTestCase {
    private let parser = NDJSONParser()
    private let screen = ScreenGeometry(size: CGSize(width: 1440, height: 900))
    private let t0 = Date(timeIntervalSince1970: 1_764_350_000)

    // MARK: - Outbound NDJSON Encoding & Real Unix Socket Delivery

    func testEncodeAlwaysListenCommandEmitsValidSingleLineNDJSON() throws {
        for enabled in [true, false] {
            let data = UISocketClient.encodeAlwaysListenCommand(enabled: enabled)
            let raw = try XCTUnwrap(String(data: data, encoding: .utf8))

            XCTAssertTrue(raw.hasSuffix("\n"), "NDJSON command must end with a single newline")
            let body = String(raw.dropLast())
            XCTAssertFalse(body.contains("\n"), "NDJSON command must contain no embedded newlines")
            XCTAssertFalse(body.contains("\r"), "NDJSON command must contain no carriage returns")
            XCTAssertEqual(raw, "{\"type\":\"always_listen\",\"enabled\":\(enabled ? "true" : "false")}\n")

            let json = try XCTUnwrap(try JSONSerialization.jsonObject(with: Data(body.utf8)) as? [String: Any])
            XCTAssertEqual(json["type"] as? String, "always_listen")
            XCTAssertEqual(json["enabled"] as? Bool, enabled)
            XCTAssertEqual(json.count, 2)
        }
    }

    func testSendAlwaysListenDeliversOverRealUnixDomainSocket() async throws {
        let sockPath = "/tmp/bip_hf_\(UUID().uuidString.prefix(8)).sock"
        let serverFD = try Self.listen(at: sockPath)
        defer {
            Darwin.close(serverFD)
            Darwin.unlink(sockPath)
        }

        // Stand-in core: accept one UI connection and read 2 NDJSON lines (enabled: true, enabled: false).
        let serverTask = Task.detached { () -> [String] in
            let clientFD = Darwin.accept(serverFD, nil, nil)
            guard clientFD >= 0 else { return [] }
            defer { Darwin.close(clientFD) }

            var received: [UInt8] = []
            var buffer = [UInt8](repeating: 0, count: 256)
            while received.filter({ $0 == 0x0A }).count < 2 {
                let count = Darwin.read(clientFD, &buffer, buffer.count)
                if count <= 0 { break }
                received.append(contentsOf: buffer[0..<count])
            }
            let raw = String(decoding: received, as: UTF8.self)
            return raw.split(separator: "\n", omittingEmptySubsequences: true).map(String.init)
        }

        let client = UISocketClient(socketPath: sockPath, initialBackoffSeconds: 0.05, maxBackoffSeconds: 0.1)
        XCTAssertFalse(client.sendAlwaysListen(enabled: true), "disconnected socket must return false")

        var sentOn = false
        var sentOff = false
        for await item in client.events() {
            if case .connected = item {
                sentOn = client.sendAlwaysListen(enabled: true)
                sentOff = client.sendAlwaysListen(enabled: false)
                break
            }
        }

        let lines = await serverTask.value
        XCTAssertTrue(sentOn)
        XCTAssertTrue(sentOff)
        XCTAssertEqual(lines.count, 2)

        let onObj = try XCTUnwrap(try JSONSerialization.jsonObject(with: Data(lines[0].utf8)) as? [String: Any])
        XCTAssertEqual(onObj["type"] as? String, "always_listen")
        XCTAssertEqual(onObj["enabled"] as? Bool, true)

        let offObj = try XCTUnwrap(try JSONSerialization.jsonObject(with: Data(lines[1].utf8)) as? [String: Any])
        XCTAssertEqual(offObj["type"] as? String, "always_listen")
        XCTAssertEqual(offObj["enabled"] as? Bool, false)
    }

    // MARK: - Inbound NDJSON Parsing (always_listen_state + additive status.always_listen)

    func testParsesAlwaysListenStateEventWithAndWithoutFollowupField() throws {
        // Minimal payload without followup_active
        let minimal = try parser.parseLine(#"{"type":"always_listen_state","enabled":true}"#).get()
        XCTAssertEqual(minimal, .alwaysListenState(AlwaysListenStateEvent(enabled: true, followupActive: false)))

        // Full payload with followup_active: true
        let withFollowup = try parser
            .parseLine(#"{"type":"always_listen_state","enabled":true,"followup_active":true}"#)
            .get()
        XCTAssertEqual(withFollowup, .alwaysListenState(AlwaysListenStateEvent(enabled: true, followupActive: true)))

        // Disabled payload
        let disabled = try parser
            .parseLine(#"{"type":"always_listen_state","enabled":false,"followup_active":false}"#)
            .get()
        XCTAssertEqual(disabled, .alwaysListenState(AlwaysListenStateEvent(enabled: false, followupActive: false)))
    }

    func testParsesAdditiveAlwaysListenOnStatusWithoutBreakingLegacyStatus() throws {
        // Legacy status line without always_listen -> nil
        let legacy = try parser
            .parseLine(#"{"type":"status","state":"idle","offline":true,"wake_word_enabled":true,"audio_rms":0.0}"#)
            .get()
        if case let .status(s) = legacy {
            XCTAssertEqual(s.state, .idle)
            XCTAssertNil(s.alwaysListen)
        } else {
            return XCTFail("Expected status event")
        }

        // Additive always_listen: true
        let active = try parser
            .parseLine(#"{"type":"status","state":"listening","offline":true,"wake_word_enabled":true,"audio_rms":0.42,"always_listen":true}"#)
            .get()
        if case let .status(s) = active {
            XCTAssertEqual(s.state, .listening)
            XCTAssertEqual(s.alwaysListen, true)
            XCTAssertEqual(s.audioRMS, 0.42, accuracy: 0.001)
        } else {
            return XCTFail("Expected status event")
        }

        // Malformed always_listen value never breaks status decoding
        let malformed = try parser
            .parseLine(#"{"type":"status","state":"acting","offline":true,"always_listen":"yes"}"#)
            .get()
        if case let .status(s) = malformed {
            XCTAssertEqual(s.state, .acting)
            XCTAssertNil(s.alwaysListen)
        } else {
            return XCTFail("Expected status event even with malformed optional field")
        }
    }

    // MARK: - MenuBarViewModel Toggle, Incoming Sync & Presentation Copy

    func testMenuBarViewModelHandsFreeToggleAndPresentationCopy() {
        var menu = MenuBarViewModel()
        let engine = ChoreographyEngine(screen: screen, connectionState: .connected, now: t0)

        // Default OFF state
        XCTAssertFalse(menu.handsFreeEnabled)
        XCTAssertFalse(menu.followupListening)
        var model = menu.presentation(engine: engine, mood: .idle)
        XCTAssertFalse(model.handsFreeEnabled)
        XCTAssertFalse(model.followupListening)
        XCTAssertEqual(model.handsFreeSubtitle, "Talk without Hey Bip")
        XCTAssertNil(model.handsFreeHeaderBadge)

        // Toggle ON -> immediate UI state + emerald copy + header pill
        XCTAssertTrue(menu.toggleHandsFree())
        XCTAssertTrue(menu.handsFreeEnabled)
        model = menu.presentation(engine: engine, mood: .idle)
        XCTAssertTrue(model.handsFreeEnabled)
        XCTAssertEqual(model.handsFreeSubtitle, "Listening continuously")
        XCTAssertEqual(model.handsFreeHeaderBadge, "Hands-Free ON")

        // Toggle OFF
        XCTAssertFalse(menu.toggleHandsFree())
        XCTAssertFalse(menu.handsFreeEnabled)
        model = menu.presentation(engine: engine, mood: .idle)
        XCTAssertFalse(model.handsFreeEnabled)
        XCTAssertEqual(model.handsFreeSubtitle, "Talk without Hey Bip")
        XCTAssertNil(model.handsFreeHeaderBadge)

        // Explicit setHandsFree
        menu.setHandsFree(true)
        XCTAssertTrue(menu.handsFreeEnabled)
        menu.setHandsFree(false)
        XCTAssertFalse(menu.handsFreeEnabled)
    }

    func testIncomingAlwaysListenStateAndStatusSyncMenuBarViewModelAndEngine() throws {
        var menu = MenuBarViewModel()
        var engine = ChoreographyEngine(screen: screen, connectionState: .connected, now: t0)

        func ingest(_ line: String) throws {
            let event = try parser.parseLine(line).get()
            engine.apply(event, now: t0)
            menu.apply(event, now: t0)
        }

        // Daemon enables Hands-Free via voice command ("stay listening")
        try ingest(#"{"type":"always_listen_state","enabled":true,"followup_active":true}"#)
        XCTAssertTrue(menu.handsFreeEnabled)
        XCTAssertTrue(menu.followupListening)
        XCTAssertTrue(engine.alwaysListenEnabled)
        XCTAssertTrue(engine.followupListening)

        var model = menu.presentation(engine: engine, mood: .listening)
        XCTAssertTrue(model.handsFreeEnabled)
        XCTAssertTrue(model.followupListening)
        XCTAssertEqual(model.handsFreeSubtitle, "Listening continuously")
        XCTAssertEqual(model.handsFreeHeaderBadge, "Hands-Free ON")

        // Subsequent legacy status without always_listen preserves handsFreeEnabled
        try ingest(#"{"type":"status","state":"idle","offline":true}"#)
        XCTAssertTrue(menu.handsFreeEnabled)

        // Daemon disables Hands-Free via voice command ("stop listening")
        try ingest(#"{"type":"always_listen_state","enabled":false,"followup_active":false}"#)
        XCTAssertFalse(menu.handsFreeEnabled)
        XCTAssertFalse(menu.followupListening)
        XCTAssertFalse(engine.alwaysListenEnabled)
        XCTAssertFalse(engine.followupListening)

        model = menu.presentation(engine: engine, mood: .idle)
        XCTAssertFalse(model.handsFreeEnabled)
        XCTAssertEqual(model.handsFreeSubtitle, "Talk without Hey Bip")
        XCTAssertNil(model.handsFreeHeaderBadge)

        // Additive status.always_listen also syncs live
        try ingest(#"{"type":"status","state":"wake_armed","offline":true,"always_listen":true}"#)
        XCTAssertTrue(menu.handsFreeEnabled)
        XCTAssertTrue(engine.alwaysListenEnabled)

        try ingest(#"{"type":"status","state":"idle","offline":true,"always_listen":false}"#)
        XCTAssertFalse(menu.handsFreeEnabled)
        XCTAssertFalse(engine.alwaysListenEnabled)

        // Blue Dot default & Switchback 1-click mascot switcher stay untouched and working
        XCTAssertEqual(menu.mascotRendererID, "dot")
        XCTAssertEqual(menu.cycleMascotStyle(), "switchback")
        XCTAssertEqual(menu.cycleMascotStyle(), "dot")
    }

    // MARK: - Helpers

    private struct SocketSetupError: Error {
        let step: String
        let code: Int32
    }

    private static func listen(at path: String) throws -> Int32 {
        Darwin.unlink(path)
        let fd = Darwin.socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { throw SocketSetupError(step: "socket", code: errno) }

        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(path.utf8)
        let maxLen = MemoryLayout.size(ofValue: addr.sun_path)
        withUnsafeMutablePointer(to: &addr.sun_path) { ptr in
            ptr.withMemoryRebound(to: UInt8.self, capacity: maxLen) { dest in
                dest.initialize(repeating: 0, count: maxLen)
                for (index, byte) in bytes.enumerated() {
                    dest[index] = byte
                }
            }
        }
        let bound = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                Darwin.bind(fd, sockPtr, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard bound == 0, Darwin.listen(fd, 2) == 0 else {
            let code = errno
            Darwin.close(fd)
            throw SocketSetupError(step: "bind/listen", code: code)
        }
        return fd
    }
}
