import XCTest
@testable import BipNativeCore

/// 29.11 live: with the T3 remote Chrome holding focus, `activate` alone was ignored (macOS 26 cooperative
/// activation) and Return / text went to the wrong window while Bip said "Pressed enter.".
final class FrontActivationTests: XCTestCase {
    private final class FakeMac {
        var focused: pid_t?
        var activateHonoured = false
        var axFrontmostHonoured = false
        var activateCalls = 0
        var axCalls = 0
        var sleeps = 0

        func activation(polls: Int = 6) -> FrontActivation {
            FrontActivation(
                focusedPid: { self.focused },
                requestActivate: { pid in self.activateCalls += 1; if self.activateHonoured { self.focused = pid } },
                setAXFrontmost: { pid in
                    self.axCalls += 1
                    if self.axFrontmostHonoured { self.focused = pid }
                    return self.axFrontmostHonoured
                },
                sleepMs: { _ in self.sleeps += 1 },
                polls: polls,
                pollMs: 1
            )
        }
    }

    func testAlreadyFocusedIsANoOp() {
        let mac = FakeMac()
        mac.focused = 42
        XCTAssertTrue(mac.activation().bringToFront(42))
        XCTAssertEqual(mac.activateCalls, 0)
        XCTAssertEqual(mac.axCalls, 0)
    }

    func testIgnoredActivateFallsBackToAXFrontmost() {
        let mac = FakeMac()
        mac.focused = 7          // the T3 remote Chrome
        mac.axFrontmostHonoured = true
        XCTAssertTrue(mac.activation().bringToFront(42))
        XCTAssertEqual(mac.focused, 42)
        XCTAssertEqual(mac.activateCalls, 1)
        XCTAssertGreaterThanOrEqual(mac.axCalls, 1)
    }

    func testNeitherRouteWorksReportsFalseAfterBoundedWait() {
        let mac = FakeMac()
        mac.focused = 7
        XCTAssertFalse(mac.activation(polls: 6).bringToFront(42))
        XCTAssertEqual(mac.sleeps, 6)
        XCTAssertEqual(mac.axCalls, 2)   // asked once more half way
    }

    func testKeyGuardRefusesWhenUserAppStaysBehindRemoteChrome() {
        let mac = FakeMac()
        mac.focused = 7
        let decision = RemoteChromeKeyGuard.decide(
            focusedIsRemoteChrome: true, userAppPid: 42, focusedPid: 7, activation: mac.activation()
        )
        XCTAssertEqual(decision, .refuse(42))
    }

    func testKeyGuardMovesFocusThenProceeds() {
        let mac = FakeMac()
        mac.focused = 7
        mac.activateHonoured = true
        let decision = RemoteChromeKeyGuard.decide(
            focusedIsRemoteChrome: true, userAppPid: 42, focusedPid: 7, activation: mac.activation()
        )
        XCTAssertEqual(decision, .movedTo(42))
        XCTAssertEqual(mac.focused, 42)
    }

    func testKeyGuardLeavesOrdinaryFocusAlone() {
        let mac = FakeMac()
        mac.focused = 42
        XCTAssertEqual(RemoteChromeKeyGuard.decide(
            focusedIsRemoteChrome: false, userAppPid: 99, focusedPid: 42, activation: mac.activation()
        ), .proceed)
        XCTAssertEqual(RemoteChromeKeyGuard.decide(
            focusedIsRemoteChrome: true, userAppPid: nil, focusedPid: 42, activation: mac.activation()
        ), .proceed)
        XCTAssertEqual(mac.activateCalls, 0)
    }
}
