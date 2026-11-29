import AppKit
import SwiftUI

// Panel, container and hit-testing hosting view adapted from codenotch by Vinz
// (https://github.com/vinzdg/codenotch, MIT License). See THIRD_PARTY_NOTICES.md.

/// The motion vocabulary, in one place so the whole notch moves like one thing.
///
/// Springs throughout: things overshoot slightly and settle, which is what makes
/// macOS motion read as physical. Damping in the high 0.7s gives one soft settle
/// rather than a wobble. Values from codenotch's `NotchMotion`.
enum NotchMotion {
    /// Folding open and shut: heavy enough to have mass, damped just under the
    /// point where it would stop dead, so it settles rather than arrives.
    static let unfold = Animation.spring(response: 0.62, dampingFraction: 0.72)
    /// Contents arriving after the shape started opening: a little quicker so
    /// they catch up with the black rather than dragging behind it.
    static let contents = Animation.spring(response: 0.48, dampingFraction: 0.8)
    /// A card travelling out of the notch: bigger object, longer way, more damping.
    static let glide = Animation.spring(response: 0.5, dampingFraction: 0.86)
    /// Picking the notch up: short and firm, settled in about a quarter second.
    static let lift = Animation.spring(response: 0.26, dampingFraction: 0.92)
    /// Contents changing inside something already moving.
    static let crossfade = Animation.easeInOut(duration: 0.16)

    /// Staggered rows, capped so a long list never feels sluggish.
    static func stagger(index: Int) -> Animation {
        contents.delay(min(Double(index) * 0.045, 0.18))
    }

    static func respectingReduceMotion(_ animation: Animation, _ reduce: Bool) -> Animation? {
        reduce ? nil : animation
    }
}

/// Borderless, non-activating panel that floats over everything, including the
/// menu bar and full-screen apps. Non-activating matters: glancing at Bib must
/// never take focus off what you were doing.
@MainActor
final class BibNotchPanel: NSPanel {
    /// Becomes key only while the plan card is up, so Return and Escape answer it.
    var allowsKeyFocus = false

    /// A press on the notch body. Return true to start tracking it as a drag
    /// or click (handled by the controller).
    var onBodyPress: ((CGPoint) -> Bool)?
    /// Right-click (or Control-click) on the notch body to show the context menu.
    var onBodyRightClick: ((NSEvent, CGPoint) -> Bool)?
    /// Pointer moved while pressed, in AppKit global coordinates.
    var onPressDragged: ((CGPoint) -> Void)?
    /// Pointer released, in AppKit global coordinates.
    var onPressReleased: ((CGPoint) -> Void)?

    init(contentRect: NSRect) {
        super.init(
            contentRect: contentRect,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        // Above the menu bar so the black body blends with the bezel.
        level = NSWindow.Level(rawValue: NSWindow.Level.mainMenu.rawValue + 3)
        collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        isMovable = false
        isMovableByWindowBackground = false
        hidesOnDeactivate = false
        becomesKeyOnlyIfNeeded = true
        isReleasedWhenClosed = false
        acceptsMouseMovedEvents = true
    }

    override var canBecomeKey: Bool { allowsKeyFocus }
    override var canBecomeMain: Bool { false }

    /// AppKit must not push the window below the menu bar.
    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect {
        frameRect
    }

    /// Presses on the notch body are claimed here, before the hosting view's
    /// SwiftUI subviews see them, so a press can become a click or a drag.
    /// Everything else (buttons on the cards and the open deck) passes through.
    override func sendEvent(_ event: NSEvent) {
        let isRightClick = event.type == .rightMouseDown
            || (event.type == .leftMouseDown && event.modifierFlags.contains(.control))
        if isRightClick {
            let location = event.locationInWindow
            let flipped = CGPoint(x: location.x, y: frame.height - location.y)
            if onBodyRightClick?(event, flipped) == true {
                return
            }
        }
        if event.type == .leftMouseDown {
            let location = event.locationInWindow
            let flipped = CGPoint(x: location.x, y: frame.height - location.y)
            if onBodyPress?(flipped) == true {
                trackPress()
                return
            }
        }
        super.sendEvent(event)
    }

    /// Blocks on this window's own event stream until the button lifts: the
    /// standard AppKit pattern for a custom drag started from `mouseDown`.
    private func trackPress() {
        while let event = nextEvent(matching: [.leftMouseDragged, .leftMouseUp]) {
            switch event.type {
            case .leftMouseDragged:
                onPressDragged?(NSEvent.mouseLocation)
            case .leftMouseUp:
                onPressReleased?(NSEvent.mouseLocation)
                return
            default:
                return
            }
        }
    }
}

/// The panel's content view: holds the hosting view and nothing else, so the
/// panel's size is ours to decide rather than SwiftUI's ideal size. Answers
/// `hitTest` with whatever its subview says and never with itself, so the
/// transparent stage stays a hole.
final class NotchContainerView: NSView {
    override func hitTest(_ point: NSPoint) -> NSView? {
        let local = convert(point, from: superview)
        guard bounds.contains(local) else { return nil }
        for subview in subviews.reversed() {
            if let hit = subview.hitTest(local) { return hit }
        }
        return nil
    }
}

/// The panel is much larger than the visible notch (it reserves room for cards),
/// so everything outside the visible chrome passes clicks through.
final class NotchHostingView<Content: View>: NSHostingView<Content> {
    /// Regions that receive events, in view coordinates (flipped, top-left origin).
    var interactiveRects: [CGRect] = []

    override func hitTest(_ point: NSPoint) -> NSView? {
        let local = convert(point, from: superview)
        guard interactiveRects.contains(where: { $0.contains(local) }) else { return nil }
        return super.hitTest(point)
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// Drives a closure once per display frame from a `CADisplayLink`.
@MainActor
final class NotchDisplayTick: NSObject {
    private let action: (CADisplayLink) -> Void

    init(_ action: @escaping (CADisplayLink) -> Void) {
        self.action = action
    }

    @objc func tick(_ link: CADisplayLink) {
        action(link)
    }
}
