import Foundation
import XCTest
@testable import BipNativeCore

final class ScopedFileSearchTests: XCTestCase {
    func testExactFilenameAppearsImmediatelyInAnUnindexedFolder() async throws {
        let fm = FileManager.default
        let folder = fm.homeDirectoryForCurrentUser.appendingPathComponent("Library/Caches/BipQA-\(UUID()).noindex", isDirectory: true)
        try fm.createDirectory(at: folder, withIntermediateDirectories: false)
        defer { try? fm.removeItem(at: folder) }
        let timers = TimerManager(playSoundOnComplete: false) { _ in }
        defer { timers.cancelAll() }
        let actions = MacActions(axReader: AXReader(), timerManager: timers)
        func find(_ name: String) async throws -> [String] {
            let response = await actions.execute(tool: "find_files", args: ["query": .string(name), "folder": .string(folder.path)])
            XCTAssertTrue(response.ok, response.detail)
            return try XCTUnwrap(response.data?["files"]?.arrayValue).compactMap(\.stringValue)
        }
        let old = folder.appendingPathComponent("Meeting notes.txt")
        let new = folder.appendingPathComponent("Meeting notes final.txt")
        try Data("QA".utf8).write(to: old)
        let created = try await find(old.lastPathComponent)
        XCTAssertEqual(created, [old.path])
        try fm.moveItem(at: old, to: new)
        let renamed = try await find(new.lastPathComponent)
        XCTAssertEqual(renamed, [new.path])
        let stale = try await find(old.lastPathComponent)
        XCTAssertEqual(stale, [])
    }
}
