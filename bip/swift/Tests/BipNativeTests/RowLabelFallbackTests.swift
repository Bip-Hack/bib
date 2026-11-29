import Foundation
import XCTest
@testable import BipNativeCore

/// Pure tests for `AXRowLabelFallback` (empty AXRow / AXCell labels) and `LaunchingProcessMatcher` (slow open_app).
final class RowLabelFallbackTests: XCTestCase {
    final class Node {
        let role: String
        let subrole: String?
        let title: String?
        let value: String?
        let children: [Node]

        init(_ role: String, subrole: String? = nil, title: String? = nil, value: String? = nil, _ children: [Node] = []) {
            self.role = role
            self.subrole = subrole
            self.title = title
            self.value = value
            self.children = children
        }
    }

    private var probes = 0

    private func find(_ row: Node, maxVisited: Int = AXRowLabelFallback.maxVisitedPerRow) -> (label: String?, visited: Int) {
        AXRowLabelFallback.findLabel(children: row.children, maxVisited: maxVisited) { node in
            self.probes += 1
            return AXRowLabelFallback.Probe(
                role: node.role, subrole: node.subrole, value: node.value, title: node.title, children: node.children
            )
        }
    }

    func testLabelFromChildStaticText() {
        // System Settings sidebar shape: AXRow > AXCell > AXStaticText "VPN"
        let row = Node("AXRow", [Node("AXCell", [Node("AXImage"), Node("AXStaticText", value: "VPN")])])
        XCTAssertTrue(AXRowLabelFallback.needsFallback(role: "AXRow", label: "", value: nil))
        let found = find(row)
        XCTAssertEqual(found.label, "VPN")
        XCTAssertEqual(found.visited, 3)
    }

    func testStaticTextTitleUsedWhenValueEmpty() {
        let cell = Node("AXCell", [Node("AXStaticText", title: "Wi-Fi", value: "  ")])
        XCTAssertEqual(find(cell).label, "Wi-Fi")
    }

    func testTextFieldDescendantAndBreadthFirstOrder() {
        let row = Node("AXRow", [
            Node("AXGroup", [Node("AXStaticText", value: "Deep")]),
            Node("AXTextField", value: "Shallow"),
        ])
        XCTAssertEqual(find(row).label, "Shallow")
    }

    func testDepthFourTextIgnored() {
        // Children are depth 1: AXGroup(1) > AXGroup(2) > AXGroup(3) > AXStaticText(4)
        let row = Node("AXRow", [Node("AXGroup", [Node("AXGroup", [Node("AXGroup", [Node("AXStaticText", value: "Too deep")])])])])
        XCTAssertNil(find(row).label)
        let depth3 = Node("AXRow", [Node("AXGroup", [Node("AXGroup", [Node("AXStaticText", value: "Ok")])])])
        XCTAssertEqual(find(depth3).label, "Ok")
    }

    func testNonEmptyOwnTitleKept() {
        XCTAssertFalse(AXRowLabelFallback.needsFallback(role: "AXRow", label: "General", value: nil))
        XCTAssertFalse(AXRowLabelFallback.needsFallback(role: "AXCell", label: "", value: "42"))
        XCTAssertTrue(AXRowLabelFallback.needsFallback(role: "AXCell", label: "  ", value: " "))
    }

    func testNonRowRoleUntouched() {
        for role in ["AXOutline", "AXGroup", "AXButton", "AXStaticText", "AXTable"] {
            XCTAssertFalse(AXRowLabelFallback.needsFallback(role: role, label: "", value: nil), role)
        }
    }

    func testVisitBudgetBoundsSearch() {
        let wide = Node("AXRow", (0..<40).map { _ in Node("AXImage") } + [Node("AXStaticText", value: "Late")])
        probes = 0
        let found = find(wide)
        XCTAssertNil(found.label)
        XCTAssertEqual(found.visited, AXRowLabelFallback.maxVisitedPerRow)
        XCTAssertEqual(probes, AXRowLabelFallback.maxVisitedPerRow)
        XCTAssertEqual(find(wide, maxVisited: 0).visited, 0)
    }

    func testSecureFieldNeverUsed() {
        let row = Node("AXRow", [Node("AXTextField", subrole: "AXSecureTextField", value: "hunter2"), Node("AXStaticText", value: "Password")])
        XCTAssertEqual(find(row).label, "Password")
    }

    func testUnreadableProbeSkipped() {
        let row = Node("AXRow", [Node("AXStaticText", value: "X")])
        let found = AXRowLabelFallback.findLabel(children: row.children) { (_: Node) in nil }
        XCTAssertNil(found.label)
        XCTAssertEqual(found.visited, 1)
    }

    // MARK: - LaunchingProcessMatcher

    func testLaunchingMatchByBundleId() {
        let cands = [
            LaunchingProcessMatcher.Candidate(pid: 10, bundleId: "com.apple.finder", bundlePath: "/System/Library/CoreServices/Finder.app"),
            LaunchingProcessMatcher.Candidate(pid: 42, bundleId: "com.microsoft.VSCode", bundlePath: "/Applications/Visual Studio Code.app"),
        ]
        XCTAssertEqual(LaunchingProcessMatcher.match(bundleId: "com.microsoft.vscode", bundlePath: "/x/y.app", in: cands), 42)
    }

    func testLaunchingMatchByPathAndTerminatedIgnored() {
        let cands = [
            LaunchingProcessMatcher.Candidate(pid: 7, bundleId: nil, bundlePath: "/Applications/Visual Studio Code.app", terminated: true),
            LaunchingProcessMatcher.Candidate(pid: 8, bundleId: nil, bundlePath: "/Applications/Visual Studio Code.app/"),
        ]
        XCTAssertEqual(LaunchingProcessMatcher.match(bundleId: nil, bundlePath: "/Applications/Visual Studio Code.app", in: cands), 8)
        XCTAssertNil(LaunchingProcessMatcher.match(bundleId: "com.none", bundlePath: "/Applications/Other.app", in: cands))
        XCTAssertNil(LaunchingProcessMatcher.match(bundleId: nil, bundlePath: "/Applications/Visual Studio Code.app", in: [cands[0]]))
    }
}
