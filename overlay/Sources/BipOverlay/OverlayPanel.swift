import AppKit
import BipOverlayCore
import SwiftUI

/// Non-activating, 100% click-through floating NSPanel strictly matching IPC_CONTRACT.md.
/// Never steals focus or breaks front-window Accessibility capture.
@MainActor
final class NonActivatingOverlayPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }

    init(screenFrame: NSRect) {
        super.init(
            contentRect: screenFrame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )

        becomesKeyOnlyIfNeeded = true
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        ignoresMouseEvents = true
        level = .screenSaver
        hidesOnDeactivate = false
        isMovable = false
        isFloatingPanel = true
        collectionBehavior = [
            .canJoinAllSpaces,
            .fullScreenAuxiliary,
            .stationary,
            .ignoresCycle,
        ]
    }
}

@MainActor
enum ScreenGeometryProvider {
    static func currentScreenAndGeometry() -> (screen: NSScreen?, geometry: ScreenGeometry) {
        let screens = NSScreen.screens
        let primaryHeight = screens.first?.frame.height ?? 900.0
        let targetScreen = NSScreen.main ?? screens.first
        let frame = targetScreen?.frame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let menuBarInset = max(24.0, Double(frame.maxY - (targetScreen?.visibleFrame.maxY ?? (frame.maxY - 28.0))))
        let geometry = ScreenGeometry.fromAppKit(
            screenFrame: frame,
            primaryDisplayHeight: primaryHeight,
            menuBarHeight: menuBarInset > 60.0 ? 28.0 : menuBarInset
        )
        return (targetScreen, geometry)
    }
}
