import XCTest
@testable import BipNativeCore

final class ChromeProfileTests: XCTestCase {
    let ps = """
      501 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --user-data-dir=/var/folders/xy/T/t3-preview-1 --no-first-run
      502 /Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Helpers/Google Chrome Helper --type=renderer
      777 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome
      903 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --user-data-dir=/tmp/t3-preview-2
      904 /usr/bin/python3 -m core.daemon
    """

    func testMainPidSkipsTempInstancesAndHelpers() {
        XCTAssertEqual(ChromeProfile.mainPid(psOutput: ps), 777)
        let procs = ChromeProfile.chromeProcesses(psOutput: ps)
        XCTAssertEqual(procs.map(\.pid), [501, 777, 903])
        XCTAssertEqual(procs.filter(\.isTemp).map(\.pid), [501, 903])
        XCTAssertTrue(ChromeProfile.isMainChrome(pid: 777, psOutput: ps))
        XCTAssertFalse(ChromeProfile.isMainChrome(pid: 501, psOutput: ps))
        XCTAssertFalse(ChromeProfile.isMainChrome(pid: 903, psOutput: ps))
    }

    func testNoMainChromeWhenOnlyTempInstancesRun() {
        let onlyTemp = ps.split(separator: "\n").filter { !$0.contains(" 777 ") }.joined(separator: "\n")
        XCTAssertNil(ChromeProfile.mainPid(psOutput: onlyTemp))
    }

    func testProfileNeverDefault() {
        XCTAssertEqual(ChromeProfile.profileDirectory(env: [:]), "Profile 1")
        for bad in ["Default", "default", " DEFAULT ", "", "../x", "--user-data-dir=/tmp"] {
            XCTAssertEqual(ChromeProfile.profileDirectory(env: ["BIP_CHROME_PROFILE": bad]), "Profile 1", bad)
        }
        XCTAssertEqual(ChromeProfile.profileDirectory(env: ["BIP_CHROME_PROFILE": "Profile 3"]), "Profile 3")
    }

    func testOpenArgumentsUseTheProfileFlag() {
        XCTAssertEqual(
            ChromeProfile.openArguments(url: "https://www.youtube.com", profile: "Profile 1"),
            ["-na", "Google Chrome", "--args", "--profile-directory=Profile 1", "https://www.youtube.com"]
        )
        XCTAssertEqual(ChromeProfile.openArguments(url: nil, profile: "Default"),
                       ["-na", "Google Chrome", "--args", "--profile-directory=Profile 1"])
        XCTAssertFalse(ChromeProfile.openArguments(url: "https://x.example", profile: "Default").joined().contains("Default"))
    }

    func testWindowChords() {
        for c in ["cmd+n", "CMD+T", "cmd+w", "cmd+shift+n"] { XCTAssertTrue(ChromeProfile.isWindowChord(c), c) }
        for c in ["cmd+c", "return", "cmd+l"] { XCTAssertFalse(ChromeProfile.isWindowChord(c), c) }
    }
}
