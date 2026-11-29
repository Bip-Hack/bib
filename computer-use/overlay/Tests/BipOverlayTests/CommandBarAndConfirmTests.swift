import BipOverlayCore
import CoreGraphics
import Darwin
import Foundation
import XCTest

final class CommandBarAndConfirmTests: XCTestCase {
    // MARK: - GlobalHotkey.commandBar (⌥⌘B)

    func testCommandBarHotkeyIsOptionCommandBWithZeroConflict() {
        let kVKAnsiB: UInt32 = 0x0B // 11
        let cmdKey: UInt32 = 0x0100
        let optionKey: UInt32 = 0x0800

        XCTAssertEqual(GlobalHotkey.commandBar.keyCode, kVKAnsiB)
        XCTAssertEqual(GlobalHotkey.commandBar.carbonModifiers, optionKey | cmdKey)
        XCTAssertEqual(GlobalHotkey.commandBar.display, "⌥⌘B")
        XCTAssertTrue(LaunchConfig.usageText.contains("⌥⌘B"))

        // Zero conflict across all 4 registered hotkeys (unique rawValue and unique key+modifiers).
        XCTAssertEqual(GlobalHotkey.allCases.count, 4)
        XCTAssertEqual(Set(GlobalHotkey.allCases.map(\.rawValue)).count, GlobalHotkey.allCases.count)
        XCTAssertEqual(
            Set(GlobalHotkey.allCases.map { "\($0.keyCode)+\($0.carbonModifiers)" }).count,
            GlobalHotkey.allCases.count
        )
        XCTAssertNotEqual(GlobalHotkey.commandBar.carbonModifiers, GlobalHotkey.pushToTalk.carbonModifiers)
        XCTAssertNotEqual(GlobalHotkey.commandBar.keyCode, GlobalHotkey.lightsOut.keyCode)
    }

    // MARK: - Outbound IPC: sendTextCommand & sendConfirmReply over real AF_UNIX socket

    func testSendTextCommandAndConfirmReplyWriteValidNDJSONOverRealUnixSocket() async throws {
        let sockPath = "/tmp/bip_ipc_\(UUID().uuidString.prefix(8)).sock"
        let serverFD = try Self.listen(at: sockPath)
        defer {
            Darwin.close(serverFD)
            Darwin.unlink(sockPath)
        }

        // Stand-in core: accepts one UI connection and reads exactly 3 NDJSON lines.
        let serverTask = Task.detached { () -> [String] in
            let clientFD = Darwin.accept(serverFD, nil, nil)
            guard clientFD >= 0 else { return [] }
            defer { Darwin.close(clientFD) }

            var received: [UInt8] = []
            var buffer = [UInt8](repeating: 0, count: 512)
            while received.filter({ $0 == 0x0A }).count < 3 {
                let count = Darwin.read(clientFD, &buffer, buffer.count)
                if count <= 0 { break }
                received.append(contentsOf: buffer[0..<count])
            }
            let raw = String(decoding: received, as: UTF8.self)
            return raw.split(separator: "\n", omittingEmptySubsequences: true).map(String.init)
        }

        let client = UISocketClient(socketPath: sockPath, initialBackoffSeconds: 0.05, maxBackoffSeconds: 0.1)
        XCTAssertFalse(client.sendTextCommand("Split Chrome & Notes"), "disconnected socket must return false")
        XCTAssertFalse(client.sendConfirmReply(actionId: "act_1", approved: true), "disconnected socket must return false")

        let trickyText = "  Split \"Chrome\" & Notes\nnow — please \\ ok  "
        var sentEmpty = true
        var sentText = false
        var sentApprove = false
        var sentCancel = false

        for await item in client.events() {
            if case .connected = item {
                sentEmpty = client.sendTextCommand("   \n\t  ")
                sentText = client.sendTextCommand(trickyText)
                sentApprove = client.sendConfirmReply(actionId: "act_allow_42", approved: true)
                sentCancel = client.sendConfirmReply(actionId: "act_cancel_99", approved: false)
                break
            }
        }

        let lines = await serverTask.value
        XCTAssertFalse(sentEmpty, "empty or whitespace-only text commands must not be sent")
        XCTAssertTrue(sentText)
        XCTAssertTrue(sentApprove)
        XCTAssertTrue(sentCancel)
        XCTAssertEqual(lines.count, 3)

        // Line 1: text_command — properly JSON-escaped, zero embedded newlines, matches core/daemon.py schema.
        let textObj = try XCTUnwrap(
            try JSONSerialization.jsonObject(with: Data(lines[0].utf8)) as? [String: Any]
        )
        XCTAssertEqual(textObj["type"] as? String, "text_command")
        XCTAssertEqual(textObj["text"] as? String, "Split \"Chrome\" & Notes\nnow — please \\ ok")

        // Line 2: confirm_reply (approved: true)
        let allowObj = try XCTUnwrap(
            try JSONSerialization.jsonObject(with: Data(lines[1].utf8)) as? [String: Any]
        )
        XCTAssertEqual(allowObj["type"] as? String, "confirm_reply")
        XCTAssertEqual(allowObj["action_id"] as? String, "act_allow_42")
        XCTAssertEqual(allowObj["approved"] as? Bool, true)

        // Line 3: confirm_reply (approved: false)
        let cancelObj = try XCTUnwrap(
            try JSONSerialization.jsonObject(with: Data(lines[2].utf8)) as? [String: Any]
        )
        XCTAssertEqual(cancelObj["type"] as? String, "confirm_reply")
        XCTAssertEqual(cancelObj["action_id"] as? String, "act_cancel_99")
        XCTAssertEqual(cancelObj["approved"] as? Bool, false)
    }

    func testEncodeHelpersNeverEmitEmbeddedNewlines() {
        XCTAssertNil(UISocketClient.encodeTextCommandLine(""))
        XCTAssertNil(UISocketClient.encodeTextCommandLine("   \n  "))

        let textLine = UISocketClient.encodeTextCommandLine("line1\nline2 \"quoted\"")
        XCTAssertNotNil(textLine)
        XCTAssertFalse(textLine?.contains("\n") ?? true)

        let replyLine = UISocketClient.encodeConfirmReplyLine(actionId: "a_1", approved: true)
        XCTAssertNotNil(replyLine)
        XCTAssertFalse(replyLine?.contains("\n") ?? true)
    }

    // MARK: - ActiveConfirmState Lifecycle

    func testActiveConfirmAppearsOnlyOnConfirmRequestAndClearsOnReplyOrExpiry() {
        let t0 = Date(timeIntervalSince1970: 1_764_350_000)
        var engine = ChoreographyEngine(screen: ScreenGeometry(size: CGSize(width: 1440, height: 900)), now: t0)
        XCTAssertNil(engine.activeConfirm)

        // A bare security_alert has no actionId and does not open the interactive confirm card.
        engine.apply(.securityAlert(SecurityAlertEvent(
            turnId: "t1",
            rule: "ax_prompt_injection",
            summary: "Blocked untrusted prompt"
        )), now: t0)
        XCTAssertNil(engine.activeConfirm)

        // confirm_request activates the interactive confirm state.
        engine.apply(.confirmRequest(ConfirmRequestEvent(
            actionId: "act_quit_slack",
            turnId: "t1",
            risk: "DESTRUCTIVE",
            tool: "quit_app",
            summary: "Quit Slack?",
            expiresMs: 12_000
        )), now: t0.addingTimeInterval(0.2))

        let active = engine.activeConfirm
        XCTAssertEqual(active?.actionId, "act_quit_slack")
        XCTAssertEqual(active?.summary, "Quit Slack?")
        XCTAssertEqual(active?.isSecurityBlock, true)
        XCTAssertEqual(active?.remainingSeconds(at: t0.addingTimeInterval(2.2)), 10)
        XCTAssertEqual(active?.remainingFraction(at: t0.addingTimeInterval(6.2)) ?? 0, 0.5, accuracy: 0.02)

        // Clicking Allow/Cancel clears activeConfirm and lifts the Crimson Lock immediately.
        engine.clearActiveConfirm(now: t0.addingTimeInterval(3.0))
        XCTAssertNil(engine.activeConfirm)
        XCTAssertFalse(engine.activeEffect.isCrimsonLock)
        XCTAssertFalse(engine.cursorFrozen)
        XCTAssertEqual(engine.agentState, .idle)

        // A second confirm expires naturally after expiresMs.
        engine.apply(.confirmRequest(ConfirmRequestEvent(
            actionId: "act_expire",
            turnId: "t2",
            summary: "Delete Draft?",
            expiresMs: 5_000
        )), now: t0.addingTimeInterval(10.0))
        XCTAssertNotNil(engine.activeConfirm)
        engine.tick(now: t0.addingTimeInterval(15.1))
        XCTAssertNil(engine.activeConfirm)
    }

    // MARK: - Layout Clamping (ConfirmActionLayout & CommandBarLayout)

    func testConfirmActionPanelStaysStrictlyInsideVisibleFrameAboveMascotDock() {
        let dockLayout = MascotDockLayout()
        let confirmLayout = ConfirmActionLayout()

        let cases: [(name: String, screen: CGRect, visible: CGRect)] = [
            ("MBP 14 bottom Dock + notch", CGRect(x: 0, y: 0, width: 1512, height: 982), CGRect(x: 0, y: 74, width: 1512, height: 870)),
            ("MBP 16 bottom Dock + notch", CGRect(x: 0, y: 0, width: 1728, height: 1117), CGRect(x: 0, y: 80, width: 1728, height: 1000)),
            ("MBP auto-hidden Dock", CGRect(x: 0, y: 0, width: 1512, height: 982), CGRect(x: 0, y: 4, width: 1512, height: 940)),
            ("Right-side Dock", CGRect(x: 0, y: 0, width: 1512, height: 982), CGRect(x: 0, y: 0, width: 1430, height: 944)),
            ("Left-side Dock", CGRect(x: 0, y: 0, width: 1512, height: 982), CGRect(x: 82, y: 0, width: 1430, height: 944)),
            ("External display right of primary", CGRect(x: 1512, y: 0, width: 2560, height: 1440), CGRect(x: 1512, y: 0, width: 2560, height: 1415)),
            ("External display left of primary", CGRect(x: -1920, y: 120, width: 1920, height: 1080), CGRect(x: -1920, y: 120, width: 1848, height: 1055)),
            ("Compact screen smaller than dock + confirm", CGRect(x: 0, y: 0, width: 300, height: 240), CGRect(x: 0, y: 40, width: 300, height: 175)),
            ("Short screen forcing vertical clamp", CGRect(x: 0, y: 0, width: 1024, height: 480), CGRect(x: 0, y: 40, width: 1024, height: 410)),
        ]

        for entry in cases {
            let dockFrame = dockLayout.appKitFrame(screenFrame: entry.screen, visibleFrame: entry.visible)
            let confirmFrame = confirmLayout.appKitFrame(
                screenFrame: entry.screen,
                visibleFrame: entry.visible,
                dockLayout: dockLayout
            )

            XCTAssertGreaterThanOrEqual(confirmFrame.minX, entry.visible.minX, "\(entry.name): minX overflow")
            XCTAssertLessThanOrEqual(confirmFrame.maxX, entry.visible.maxX, "\(entry.name): maxX overflow")
            XCTAssertGreaterThanOrEqual(confirmFrame.minY, entry.visible.minY, "\(entry.name): minY overflow")
            XCTAssertLessThanOrEqual(confirmFrame.maxY, entry.visible.maxY, "\(entry.name): maxY overflow")

            // On standard desktop screens with vertical room, confirm sits cleanly above the mascot dock with zero overlap.
            let neededHeight = dockLayout.panelSize.height + dockLayout.margin + confirmLayout.spacingAboveDock + confirmLayout.panelSize.height
            if entry.visible.width >= max(dockLayout.panelSize.width, confirmLayout.panelSize.width) + dockLayout.margin,
               entry.visible.height >= neededHeight
            {
                XCTAssertEqual(confirmFrame.maxX, dockFrame.maxX, accuracy: 1e-6, "\(entry.name): trailing edge alignment")
                XCTAssertEqual(confirmFrame.minY, dockFrame.maxY + confirmLayout.spacingAboveDock, accuracy: 1e-6, "\(entry.name): stacked above dock")
                XCTAssertFalse(confirmFrame.intersects(dockFrame), "\(entry.name): must not overlap mascot dock")
            }
        }
    }

    func testCommandBarLayoutCentersInUpperThirdAndClampsInsideVisibleFrame() {
        let layout = CommandBarLayout()
        XCTAssertEqual(layout.panelSize.width, 560.0)

        let screen = CGRect(x: 0, y: 0, width: 1512, height: 982)
        let visible = CGRect(x: 0, y: 74, width: 1512, height: 870)
        let frame = layout.appKitFrame(screenFrame: screen, visibleFrame: visible)

        XCTAssertEqual(frame.midX, visible.midX, accuracy: 1e-6)
        XCTAssertGreaterThan(frame.midY, visible.midY, "must sit in the upper half (upper third) in AppKit coordinates")
        XCTAssertGreaterThanOrEqual(frame.minX, visible.minX)
        XCTAssertLessThanOrEqual(frame.maxX, visible.maxX)
        XCTAssertGreaterThanOrEqual(frame.minY, visible.minY)
        XCTAssertLessThanOrEqual(frame.maxY, visible.maxY)

        // Narrow screen clamps cleanly without overflowing.
        let narrow = CGRect(x: 0, y: 0, width: 420, height: 300)
        let narrowFrame = layout.appKitFrame(screenFrame: narrow, visibleFrame: narrow)
        XCTAssertEqual(narrowFrame.width, 420.0)
        XCTAssertGreaterThanOrEqual(narrowFrame.minX, 0.0)
        XCTAssertLessThanOrEqual(narrowFrame.maxX, 420.0)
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
