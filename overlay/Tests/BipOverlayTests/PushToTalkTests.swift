import BipOverlayCore
import Darwin
import Foundation
import XCTest

final class PushToTalkTests: XCTestCase {
    func testGlobalHotkeysAreOptionSpaceAndOptionCommandL() {
        // Carbon constants, spelled out so the pure target needs no Carbon import.
        let kVKSpace: UInt32 = 0x31
        let kVKAnsiL: UInt32 = 0x25
        let cmdKey: UInt32 = 0x0100
        let optionKey: UInt32 = 0x0800

        XCTAssertEqual(GlobalHotkey.pushToTalk.keyCode, kVKSpace)
        XCTAssertEqual(GlobalHotkey.pushToTalk.carbonModifiers, optionKey)
        XCTAssertEqual(GlobalHotkey.pushToTalk.display, "⌥Space")

        // The existing Lights Out hotkey keeps its id, key and modifiers.
        XCTAssertEqual(GlobalHotkey.lightsOut.rawValue, 1)
        XCTAssertEqual(GlobalHotkey.lightsOut.keyCode, kVKAnsiL)
        XCTAssertEqual(GlobalHotkey.lightsOut.carbonModifiers, optionKey | cmdKey)
        XCTAssertEqual(GlobalHotkey.lightsOut.display, "⌥⌘L")

        // Every hotkey has its own id and its own key combination.
        XCTAssertEqual(Set(GlobalHotkey.allCases.map(\.rawValue)).count, GlobalHotkey.allCases.count)
        XCTAssertEqual(
            Set(GlobalHotkey.allCases.map { "\($0.keyCode)+\($0.carbonModifiers)" }).count,
            GlobalHotkey.allCases.count
        )
        XCTAssertTrue(LaunchConfig.usageText.contains("⌥Space"))
    }

    func testTriggerListenIsOneNDJSONLineTheCoreAccepts() throws {
        XCTAssertFalse(UISocketClient.triggerListenLine.contains("\n"))
        let object = try JSONSerialization.jsonObject(with: Data(UISocketClient.triggerListenLine.utf8))
        XCTAssertEqual(object as? [String: String], ["type": "trigger_listen"])
    }

    func testSendTriggerListenWritesTheCommandOverTheOpenUISocket() async throws {
        let sockPath = "/tmp/bip_ptt_\(UUID().uuidString.prefix(8)).sock"
        let serverFD = try Self.listen(at: sockPath)
        defer {
            Darwin.close(serverFD)
            Darwin.unlink(sockPath)
        }

        // The core side: accept one UI client and read exactly one line from it.
        let serverTask = Task.detached { () -> String in
            let clientFD = Darwin.accept(serverFD, nil, nil)
            guard clientFD >= 0 else { return "accept failed" }
            defer { Darwin.close(clientFD) }

            var received: [UInt8] = []
            var buffer = [UInt8](repeating: 0, count: 256)
            while !received.contains(0x0A) {
                let count = Darwin.read(clientFD, &buffer, buffer.count)
                if count <= 0 { break }
                received.append(contentsOf: buffer[0..<count])
            }
            return String(decoding: received, as: UTF8.self)
        }

        let client = UISocketClient(socketPath: sockPath, initialBackoffSeconds: 0.05, maxBackoffSeconds: 0.1)
        XCTAssertFalse(client.sendTriggerListen(), "nothing to write to before the socket is open")

        var delivered = false
        for await item in client.events() {
            if case .connected = item {
                // Same connection the events arrive on: no second socket, no reconnect.
                delivered = client.sendTriggerListen()
                break
            }
        }

        let line = await serverTask.value
        XCTAssertTrue(delivered)
        XCTAssertEqual(line, "{\"type\":\"trigger_listen\"}\n")
    }

    func testSendTriggerListenReportsFailureWithoutACore() {
        let client = UISocketClient(socketPath: "/tmp/bip_ptt_missing_\(UUID().uuidString.prefix(8)).sock")
        XCTAssertFalse(client.sendTriggerListen())
    }

    // MARK: Helpers

    private struct SocketSetupError: Error {
        let step: String
        let code: Int32
    }

    /// Binds and listens on a Unix domain socket under /tmp (short path: `sun_path` holds 104 bytes).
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
