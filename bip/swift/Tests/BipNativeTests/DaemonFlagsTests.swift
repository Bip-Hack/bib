import XCTest
@testable import BipNativeCore

final class DaemonFlagsTests: XCTestCase {
    func testEmptyAndMissing() {
        XCTAssertEqual(DaemonFlags.parse(nil), [])
        XCTAssertEqual(DaemonFlags.parse(""), [])
    }

    func testWhitelistOrderAndDedup() {
        XCTAssertEqual(DaemonFlags.parse("--no-tts --no-mic --no-tts"), ["--no-mic", "--no-tts"])
        XCTAssertEqual(DaemonFlags.parse("--no-mic,--offline"), ["--no-mic", "--offline"])
    }

    func testUnknownAndInjectionTokensAreDropped() {
        XCTAssertEqual(DaemonFlags.parse("--model /tmp/evil --no-mic ; rm -rf ~"), ["--no-mic"])
        XCTAssertEqual(DaemonFlags.parse("--no-mic;"), [], "a token with trailing shell syntax is not a flag")
        XCTAssertEqual(DaemonFlags.parse("--socket /tmp/x"), [])
    }

    func testOfflineWinsOverOnline() {
        XCTAssertEqual(DaemonFlags.parse("--online --offline"), ["--offline"])
        XCTAssertEqual(DaemonFlags.parse("--online"), ["--online"])
    }
}
