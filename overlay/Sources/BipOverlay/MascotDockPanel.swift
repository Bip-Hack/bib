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

    /// Keeps AppKit's frame constraint strictly within `visibleFrame` so the dock panel never drifts off-screen.
    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect {
        guard let visible = (screen ?? self.screen)?.visibleFrame, !visible.isEmpty else {
            return frameRect
        }
        let width = min(frameRect.width, visible.width)
        let height = min(frameRect.height, visible.height)
        let x = min(max(frameRect.minX, visible.minX), visible.maxX - width)
        let y = min(max(frameRect.minY, visible.minY), visible.maxY - height)
        return NSRect(x: x, y: y, width: width, height: height)
    }

    /// Re-pins the panel to the bottom-right corner of `screen` strictly inside `screen.visibleFrame`
    /// and returns the mascot's center in overlay-local coordinates (the origin of the eye-tracking vector).
    @discardableResult
    func pin(to screen: NSScreen, geometry: ScreenGeometry, layout: MascotDockLayout) -> PointPayload {
        let targetFrame = layout.appKitFrame(screenFrame: screen.frame, visibleFrame: screen.visibleFrame)
        contentMinSize = targetFrame.size
        contentMaxSize = targetFrame.size
        setFrame(targetFrame, display: true)
        contentView?.frame = NSRect(origin: .zero, size: targetFrame.size)

        let insets = MascotSafeInsets.fromAppKit(screenFrame: screen.frame, visibleFrame: screen.visibleFrame)
        let liveGeometry = ScreenGeometry(
            size: screen.frame.size,
            globalTopLeftOrigin: geometry.globalTopLeftOrigin,
            menuBarHeight: geometry.menuBarHeight
        )
        return layout.mascotCenter(in: liveGeometry, safeInsets: insets)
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
    var rendererID: String? = nil
    let pointerTracker: MascotPointerTracker

    var body: some View {
        let presentation = viewModel.presentation
        let mascot = viewModel.mascot
        let visible = presentation.mascotVisible
        let bubble = presentation.bubblesVisible ? mascot.bubble : nil
        let activeRendererID = rendererID ?? viewModel.mascotRendererID
        let inset = CGFloat(layout.contentInset)
        let mascotSide = CGFloat(layout.mascotSize)
        let bubbleMaxWidth = CGFloat(layout.effectiveBubbleMaxWidth)
        let timerMaxWidth = max(80.0, layout.panelSize.width - inset * 2.0 - mascotSide - 8.0)

        VStack(alignment: .trailing, spacing: 2) {
            Spacer(minLength: 0)

            if let bubble {
                MascotBubbleView(
                    bubble: bubble,
                    tailInset: mascotSide / 2.0,
                    maxWidth: bubbleMaxWidth
                )
                .transition(.scale(scale: 0.8, anchor: .bottomTrailing).combined(with: .opacity))
            }

            HStack(alignment: .bottom, spacing: 6) {
                if let timer = presentation.runningTimer {
                    MascotTimerChipView(timer: timer)
                        .frame(maxWidth: timerMaxWidth, alignment: .trailing)
                        .padding(.bottom, 10)
                        .transition(.move(edge: .trailing).combined(with: .opacity))
                }

                BipMascotView(
                    state: mascot,
                    size: mascotSide,
                    rendererID: activeRendererID,
                    isAnimating: visible,
                    pointerProvider: { [pointerTracker] in pointerTracker.localPointer() }
                )
                .layoutPriority(1)
            }
        }
        .padding(inset)
        .frame(
            width: layout.panelSize.width,
            height: layout.panelSize.height,
            alignment: .bottomTrailing
        )
        .clipped()
        .scaleEffect(visible ? 1.0 : 0.55, anchor: .bottomTrailing)
        .opacity(visible ? 1.0 : 0.0)
        .animation(.spring(response: 0.34, dampingFraction: 0.8), value: visible)
        .animation(.spring(response: 0.30, dampingFraction: 0.8), value: bubble)
        .animation(.spring(response: 0.30, dampingFraction: 0.85), value: presentation.runningTimer)
        .allowsHitTesting(false)
    }
}
