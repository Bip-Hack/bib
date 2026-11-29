import BipOverlayCore
import CoreGraphics
import Foundation
import XCTest

/// Dragging the notch eyes into the hardware notch: geometry, snap zone, state machine and persistence.
/// The cutout and screen-selection cases are ported from the team's NotchDockingTests (Bip-Hack/bib).
final class NotchDockTests: XCTestCase {
    private let macBook16 = CGRect(x: 0, y: 0, width: 1728, height: 1117)
    private let macStudio = CGRect(x: 0, y: 0, width: 1920, height: 1080)
    private let cutout = HardwareCutout(width: 185, height: 32)

    // MARK: Ported from the team

    func testMeasuresCutoutFromMenuBarStrips() {
        let measured = HardwareCutout.measure(
            screenWidth: 1728,
            safeAreaTop: 32,
            auxiliaryLeft: CGRect(x: 0, y: 1085, width: 764, height: 32),
            auxiliaryRight: CGRect(x: 949, y: 1085, width: 779, height: 32)
        )
        XCTAssertEqual(measured, HardwareCutout(width: 185, height: 32))
    }

    func testKeepsCutoutDepthWhenMenuBarAutoHides() {
        let measured = HardwareCutout.measure(
            screenWidth: 1728,
            safeAreaTop: 0,
            auxiliaryLeft: CGRect(x: 0, y: 1085, width: 764, height: 32),
            auxiliaryRight: CGRect(x: 949, y: 1085, width: 779, height: 32)
        )
        XCTAssertEqual(measured?.height, 32)
    }

    func testDisplayWithoutStripsHasNoCutout() {
        XCTAssertNil(HardwareCutout.measure(screenWidth: 1920, safeAreaTop: 0, auxiliaryLeft: nil, auxiliaryRight: nil))
    }

    func testSelectsSavedScreenThenFallbackThenFirst() {
        let ids: [String?] = ["A", "B", "C"]
        XCTAssertEqual(NotchDockGeometry.selectScreenIndex(identifiers: ids, preferred: "C", fallbackIndex: 1), 2)
        XCTAssertEqual(NotchDockGeometry.selectScreenIndex(identifiers: ids, preferred: "Z", fallbackIndex: 1), 1)
        XCTAssertEqual(NotchDockGeometry.selectScreenIndex(identifiers: ids, preferred: nil, fallbackIndex: nil), 0)
        XCTAssertNil(NotchDockGeometry.selectScreenIndex(identifiers: [], preferred: "A", fallbackIndex: 0))
    }

    // MARK: Geometry

    func testBandIsWeldedToTheHardwareNotch() {
        let notch = NotchDockGeometry.notchRect(screenFrame: macBook16, cutout: cutout, menuBarHeight: 37)
        XCTAssertEqual(notch, CGRect(x: 771.5, y: 1085, width: 185, height: 32))
        let body = NotchDockGeometry.bodyRect(screenFrame: macBook16, cutout: cutout, menuBarHeight: 37)
        XCTAssertEqual(body.maxY, macBook16.maxY, "the band touches the top edge")
        XCTAssertEqual(body.midX, macBook16.midX)
        XCTAssertGreaterThan(body.width, notch.width, "wings either side of the camera housing")
        XCTAssertEqual(NotchDockGeometry.solidBandDepth(cutout: cutout, menuBarHeight: 37), 32)
    }

    func testScreenWithoutNotchDocksUnderTheMenuBarAtTopCentre() {
        let notch = NotchDockGeometry.notchRect(screenFrame: macStudio, cutout: nil, menuBarHeight: 25)
        XCTAssertEqual(notch.height, 25)
        XCTAssertEqual(notch.midX, macStudio.midX)
        XCTAssertEqual(notch.maxY, macStudio.maxY)
        XCTAssertEqual(NotchDockGeometry.solidBandDepth(cutout: nil, menuBarHeight: 0), NotchDockGeometry.fallbackMenuBarHeight)
    }

    func testPanelContainsTheBodyAndStaysOnScreen() {
        let screen = CGRect(x: 1728, y: -200, width: 2560, height: 1440)
        let body = NotchDockGeometry.bodyRect(screenFrame: screen, cutout: nil, menuBarHeight: 25)
        let panel = NotchDockGeometry.panelFrame(screenFrame: screen, cutout: nil, menuBarHeight: 25)
        XCTAssertTrue(panel.contains(body))
        XCTAssertTrue(screen.contains(panel))
        XCTAssertEqual(panel.maxY, screen.maxY)
    }

    func testSnapZoneReachesAboutEightyPointsAroundTheNotch() {
        let body = NotchDockGeometry.bodyRect(screenFrame: macBook16, cutout: cutout, menuBarHeight: 37)
        func inZone(_ point: CGPoint) -> Bool {
            NotchDockGeometry.isInSnapZone(point, screenFrame: macBook16, cutout: cutout, menuBarHeight: 37)
        }
        XCTAssertTrue(inZone(CGPoint(x: macBook16.midX, y: macBook16.maxY - 1)))
        XCTAssertTrue(inZone(CGPoint(x: macBook16.midX, y: body.minY - 79)))
        XCTAssertFalse(inZone(CGPoint(x: macBook16.midX, y: body.minY - 81)))
        XCTAssertTrue(inZone(CGPoint(x: body.maxX + 79, y: macBook16.maxY - 10)))
        XCTAssertFalse(inZone(CGPoint(x: body.maxX + 81, y: macBook16.maxY - 10)))
        XCTAssertFalse(inZone(CGPoint(x: 200, y: 500)), "the middle of the desktop never docks")
    }

    func testBreakawayNeedsARealPull() {
        let start = CGPoint(x: 864, y: 1100)
        XCTAssertFalse(NotchDockGeometry.breaksAway(from: start, to: CGPoint(x: 870, y: 1090)))
        XCTAssertTrue(NotchDockGeometry.breaksAway(from: start, to: CGPoint(x: 864, y: 1060)))
    }

    func testDocksOnTheScreenWithTheNotch() {
        XCTAssertEqual(NotchDockGeometry.dockScreenIndex(hasCutout: [false, true], fallbackIndex: 0), 1)
        XCTAssertEqual(NotchDockGeometry.dockScreenIndex(hasCutout: [false, false], fallbackIndex: 1), 1)
        XCTAssertEqual(NotchDockGeometry.dockScreenIndex(hasCutout: [false], fallbackIndex: 5), 0)
        XCTAssertNil(NotchDockGeometry.dockScreenIndex(hasCutout: [], fallbackIndex: 0))
    }

    // MARK: State machine

    func testDragIntoZoneShowsHintThenDocksOnRelease() {
        var machine = NotchDockStateMachine()
        XCTAssertEqual(machine.handle(.dragMoved(inZone: false)), .floating)
        XCTAssertEqual(machine.handle(.dragMoved(inZone: true)), .hovering)
        XCTAssertTrue(machine.showsHint)
        XCTAssertEqual(machine.handle(.dragMoved(inZone: false)), .floating, "the hint leaves with the pointer")
        XCTAssertEqual(machine.handle(.dragMoved(inZone: true)), .hovering)
        XCTAssertEqual(machine.handle(.dragEnded(inZone: true)), .docked)
        XCTAssertTrue(machine.isDocked)
        XCTAssertFalse(machine.showsHint)
    }

    func testReleaseOutsideZoneStaysFloating() {
        var machine = NotchDockStateMachine()
        machine.handle(.dragMoved(inZone: true))
        XCTAssertEqual(machine.handle(.dragEnded(inZone: false)), .floating)
    }

    func testPullingOutUndocksAndReleasingBackRedocks() {
        var machine = NotchDockStateMachine(phase: .docked)
        XCTAssertEqual(machine.handle(.dragMoved(inZone: true)), .docked, "small jitters never undock")
        XCTAssertEqual(machine.handle(.pulledOut), .floating)
        XCTAssertEqual(machine.handle(.dragMoved(inZone: true)), .hovering)
        XCTAssertEqual(machine.handle(.dragEnded(inZone: true)), .docked)
    }

    func testDockUnavailableAlwaysFloats() {
        var machine = NotchDockStateMachine(phase: .docked)
        XCTAssertEqual(machine.handle(.dockUnavailable), .floating)
        XCTAssertEqual(machine.handle(.pulledOut), .floating)
    }

    // MARK: Persistence

    func testDockStatePersistsAcrossRestarts() throws {
        let suite = "bip.notchdock.tests.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        XCTAssertFalse(NotchDockStore(defaults: defaults).isDocked)
        NotchDockStore(defaults: defaults).save(docked: true)
        XCTAssertTrue(NotchDockStore(defaults: defaults).isDocked, "a fresh store (a restart) reads it back")
        NotchDockStore(defaults: defaults).save(docked: false)
        XCTAssertFalse(NotchDockStore(defaults: defaults).isDocked)
    }

    func testDockStoreLeavesTheFreePositionAlone() throws {
        let suite = "bip.notchdock.tests.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        MascotPositionStore(defaults: defaults).save(CGPoint(x: 400, y: 300))
        NotchDockStore(defaults: defaults).save(docked: true)
        XCTAssertEqual(defaults.double(forKey: MascotPositionStore.savedOriginXKey), 400)
        XCTAssertEqual(defaults.double(forKey: MascotPositionStore.savedOriginYKey), 300)
    }
}
