import AppKit
import BipOverlayCore
import SwiftUI

/// Floating borderless corner panel for the Bip mascot, pinned bottom-right inside the safe area
/// (above the Dock, clear of bottom-center input bars). Always click-through and non-activating,
/// so it can never steal focus or break front-window Accessibility capture.
@MainActor
final class MascotDockPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }

    init(frame: NSRect) {
        super.init(
            contentRect: frame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )

        becomesKeyOnlyIfNeeded = true
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        ignoresMouseEvents = true
        // Above app windows and the Dock, below the `.screenSaver` cursor overlay: the glowing cursor
        // passes in front of the mascot and the Lights Out curtain covers it.
        level = .statusBar
        hidesOnDeactivate = false
        isMovable = false
        isFloatingPanel = true
        isReleasedWhenClosed = false
        animationBehavior = .none
        collectionBehavior = [
            .canJoinAllSpaces,
            .fullScreenAuxiliary,
            .stationary,
            .ignoresCycle,
        ]
    }

    /// Re-pins the panel to the bottom-right corner of `screen` and returns the mascot's center
    /// in overlay-local coordinates (the origin of the eye-tracking vector).
    @discardableResult
    func pin(to screen: NSScreen, geometry: ScreenGeometry, layout: MascotDockLayout) -> PointPayload {
        let insets = MascotSafeInsets.fromAppKit(screenFrame: screen.frame, visibleFrame: screen.visibleFrame)
        let localRect = layout.panelRect(in: geometry, safeInsets: insets)
        setFrame(MascotDockLayout.appKitFrame(forLocal: localRect, screenFrame: screen.frame), display: true)
        return layout.mascotCenter(in: geometry, safeInsets: insets)
    }
}

/// Reads the user's own mouse pointer in overlay-local top-left coordinates (no permissions needed).
@MainActor
final class MascotPointerTracker {
    var screenFrame: CGRect

    init(screenFrame: CGRect) {
        self.screenFrame = screenFrame
    }

    func localPointer() -> PointPayload {
        let location = NSEvent.mouseLocation
        return PointPayload(
            x: Double(location.x - screenFrame.minX),
            y: Double(screenFrame.maxY - location.y)
        )
    }
}

/// Root view of the corner panel: speech bubble on top, timer chip and mascot on the bottom edge.
struct MascotDockView: View {
    let viewModel: OverlayViewModel
    let layout: MascotDockLayout
    let rendererID: String?
    let pointerTracker: MascotPointerTracker

    var body: some View {
        let presentation = viewModel.presentation
        let mascot = viewModel.mascot
        let visible = presentation.mascotVisible
        let bubble = presentation.bubblesVisible ? mascot.bubble : nil

        VStack(alignment: .trailing, spacing: 0) {
            Spacer(minLength: 0)

            if let bubble {
                MascotBubbleView(bubble: bubble, tailInset: CGFloat(layout.mascotSize) / 2.0)
                    .transition(.scale(scale: 0.8, anchor: .bottomTrailing).combined(with: .opacity))
            }

            HStack(alignment: .bottom, spacing: 2) {
                if let timer = presentation.runningTimer {
                    MascotTimerChipView(timer: timer)
                        .padding(.bottom, 10)
                        .transition(.move(edge: .trailing).combined(with: .opacity))
                }

                BipMascotView(
                    state: mascot,
                    size: CGFloat(layout.mascotSize),
                    rendererID: rendererID,
                    isAnimating: visible,
                    pointerProvider: { [pointerTracker] in pointerTracker.localPointer() }
                )
            }
        }
        .frame(
            width: layout.panelSize.width,
            height: layout.panelSize.height,
            alignment: .bottomTrailing
        )
        .scaleEffect(visible ? 1.0 : 0.55, anchor: .bottomTrailing)
        .opacity(visible ? 1.0 : 0.0)
        .animation(.spring(response: 0.34, dampingFraction: 0.8), value: visible)
        .animation(.spring(response: 0.30, dampingFraction: 0.8), value: bubble)
        .animation(.spring(response: 0.30, dampingFraction: 0.85), value: presentation.runningTimer)
        .allowsHitTesting(false)
    }
}
