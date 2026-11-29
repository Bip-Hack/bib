import Foundation
import XCTest
@testable import BipNativeCore

/// Pure tests for `AXPressNoOpPolicy` (AXPress reports success but nothing happens) and the plain
/// `timeout` error of `SafeProcessRunner`.
final class AXPressNoOpPolicyTests: XCTestCase {
    private let base = ClickFingerprint(
        appWindowCount: 1,
        focusedWindowTitle: "Photo Booth",
        focusedWindowChildCount: 7,
        focusedElement: "AXButton|take photo|42",
        elementValue: nil,
        elementEnabled: true
    )

    private func decide(
        after: ClickFingerprint,
        before: ClickFingerprint? = nil,
        vanished: Bool = false,
        role: String = "AXButton",
        bundleId: String? = "com.apple.PhotoBooth",
        hits: Bool = true,
        denylist: Set<String> = AXPressNoOpPolicy.pointerFallbackDenylist
    ) -> Bool {
        AXPressNoOpPolicy.shouldPointerFallback(
            before: before ?? base,
            after: after,
            elementVanished: vanished,
            role: role,
            bundleId: bundleId,
            pointHitsTargetApp: hits,
            denylist: denylist
        )
    }

    func testIdenticalFingerprintFallsBack() {
        XCTAssertTrue(decide(after: base))
    }

    func testEveryVerifiedRoleFallsBackWhenIdentical() {
        for role in ["AXButton", "AXMenuButton", "AXCheckBox", "AXRadioButton", "AXLink"] {
            XCTAssertTrue(decide(after: base, role: role), role)
        }
    }

    func testChangedTitleDoesNotFallBack() {
        var after = base
        after.focusedWindowTitle = "Photo Booth - Effects"
        XCTAssertFalse(decide(after: after))
    }

    func testChangedChildCountDoesNotFallBack() {
        var after = base
        after.focusedWindowChildCount = 8
        XCTAssertFalse(decide(after: after))
    }

    func testChangedValueDoesNotFallBack() {
        let before = ClickFingerprint(appWindowCount: 1, elementValue: "0", elementEnabled: true)
        var after = before
        after.elementValue = "1"
        XCTAssertFalse(decide(after: after, before: before, role: "AXCheckBox"))
    }

    func testChangedEnabledFocusOrWindowCountDoesNotFallBack() {
        var a = base; a.elementEnabled = false
        var b = base; b.focusedElement = "AXTextField||7"
        var c = base; c.appWindowCount = 2
        for after in [a, b, c] {
            XCTAssertFalse(decide(after: after))
        }
    }

    func testVanishedElementDoesNotFallBack() {
        XCTAssertFalse(decide(after: base, vanished: true))
    }

    func testDenylistedBundleDoesNotFallBack() {
        XCTAssertFalse(decide(after: base, denylist: ["com.apple.PhotoBooth"]))
        XCTAssertTrue(AXPressNoOpPolicy.pointerFallbackDenylist.isEmpty)
    }

    func testNonButtonRoleDoesNotFallBack() {
        for role in ["AXTextField", "AXMenuItem", "AXScrollArea", "AXWindow", ""] {
            XCTAssertFalse(decide(after: base, role: role), role)
        }
    }

    func testRowLikeRolesFallBackWhenUnchanged() {
        for role in ["AXRow", "AXCell", "AXStaticText", "AXImage", "AXGroup", "AXOutlineRow"] {
            XCTAssertTrue(decide(after: base, role: role), role)
        }
    }

    func testAnyRoleWithPressActionIsVerified() {
        XCTAssertTrue(AXPressNoOpPolicy.verifies(role: "AXMenuItem", hasPressAction: true))
        XCTAssertFalse(AXPressNoOpPolicy.verifies(role: "AXMenuItem", hasPressAction: false))
        XCTAssertTrue(AXPressNoOpPolicy.shouldPointerFallback(
            before: base, after: base, elementVanished: false, role: "AXUnknown",
            bundleId: "com.example", hasPressAction: true
        ))
    }

    func testSelectionChangeCountsAsEffect() {
        var before = base
        before.selectedRows = "1|100"
        var after = before
        after.selectedRows = "1|200"
        XCTAssertFalse(decide(after: after, before: before, role: "AXRow"))
        XCTAssertTrue(decide(after: before, before: before, role: "AXRow"))
    }

    func testFocusChangeOnRowCountsAsEffect() {
        var after = base
        after.focusedElement = "AXRow|Threads|7"
        XCTAssertFalse(decide(after: after, role: "AXRow"))
    }

    // MARK: Chromium / Electron routing

    func testElectronAndCefBundlesDetected() {
        XCTAssertTrue(ChromiumClickPolicy.isChromiumBundle(frameworks: ["Electron Framework.framework", "Squirrel.framework"]))
        XCTAssertTrue(ChromiumClickPolicy.isChromiumBundle(frameworks: ["Chromium Embedded Framework.framework"]))
        XCTAssertFalse(ChromiumClickPolicy.isChromiumBundle(frameworks: ["Sparkle.framework", "Electronics.framework"]))
        XCTAssertFalse(ChromiumClickPolicy.isChromiumBundle(frameworks: []))
    }

    func testChromiumAppCheckIsCachedAndSafeOnMissingBundle() throws {
        XCTAssertFalse(ChromiumClickPolicy.isChromiumApp(bundleURL: nil))
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("FakeElectron-\(UUID().uuidString).app")
        let fw = dir.appendingPathComponent("Contents/Frameworks/Electron Framework.framework")
        try FileManager.default.createDirectory(at: fw, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        XCTAssertTrue(ChromiumClickPolicy.isChromiumApp(bundleURL: dir))
        try FileManager.default.removeItem(at: dir)
        XCTAssertTrue(ChromiumClickPolicy.isChromiumApp(bundleURL: dir), "cached per bundle path")
        let plain = FileManager.default.temporaryDirectory.appendingPathComponent("Plain-\(UUID().uuidString).app")
        XCTAssertFalse(ChromiumClickPolicy.isChromiumApp(bundleURL: plain))
    }

    func testWebAreaAncestry() {
        XCTAssertTrue(ChromiumClickPolicy.isInsideWebArea(role: "AXGroup", ancestorRoles: ["AXGroup", "AXGroup", "AXWebArea"]))
        XCTAssertTrue(ChromiumClickPolicy.isInsideWebArea(role: "AXWebArea", ancestorRoles: []))
        XCTAssertFalse(ChromiumClickPolicy.isInsideWebArea(role: "AXButton", ancestorRoles: ["AXToolbar", "AXWindow"]))
        let deep = Array(repeating: "AXGroup", count: ChromiumClickPolicy.maxAncestorDepth) + ["AXWebArea"]
        XCTAssertFalse(ChromiumClickPolicy.isInsideWebArea(role: "AXGroup", ancestorRoles: deep))
    }

    func testPointerPrimaryOnlyForVisibleChromiumTargets() {
        XCTAssertTrue(ChromiumClickPolicy.pointerIsPrimary(isChromiumApp: true, insideWebArea: false, hasVisibleRect: true, pointHitsTargetApp: true))
        XCTAssertTrue(ChromiumClickPolicy.pointerIsPrimary(isChromiumApp: false, insideWebArea: true, hasVisibleRect: true, pointHitsTargetApp: true))
        XCTAssertFalse(ChromiumClickPolicy.pointerIsPrimary(isChromiumApp: false, insideWebArea: false, hasVisibleRect: true, pointHitsTargetApp: true))
        XCTAssertFalse(ChromiumClickPolicy.pointerIsPrimary(isChromiumApp: true, insideWebArea: true, hasVisibleRect: false, pointHitsTargetApp: true))
        XCTAssertFalse(ChromiumClickPolicy.pointerIsPrimary(isChromiumApp: true, insideWebArea: true, hasVisibleRect: true, pointHitsTargetApp: false))
    }

    func testUnreadableFingerprintDoesNotFallBack() {
        XCTAssertFalse(decide(after: ClickFingerprint(), before: ClickFingerprint()))
    }

    func testPointOverAnotherAppDoesNotFallBack() {
        XCTAssertFalse(decide(after: base, hits: false))
    }

    func testTimeoutErrorIsPlainCategory() {
        let err = SafeProcessRunner.timeoutError
        XCTAssertEqual(err.code, 124)
        XCTAssertEqual(err.localizedDescription, "timeout")
    }

    func testRealTimeoutSurfacesPlainCategory() {
        XCTAssertThrowsError(
            try SafeProcessRunner.run(executablePath: "/bin/sleep", arguments: ["5"], timeoutSec: 0.2)
        ) { error in
            let ns = error as NSError
            XCTAssertEqual(ns.code, 124)
            XCTAssertEqual(ns.localizedDescription, "timeout")
            XCTAssertFalse(ns.localizedDescription.contains("/bin/sleep"))
        }
    }
}
