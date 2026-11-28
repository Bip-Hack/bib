import Foundation

/// Pure state machine driving transitions between `collapsed`, `peek`, and `expanded`
/// notch docking states.
public struct NotchDockStateMachine: Sendable, Equatable {
    public enum Event: Sendable, Equatable {
        case hoverEntered
        case hoverExited
        case activityChanged(isActive: Bool)
        case expand
        case collapse
        case toggleExpand
        case dockModeDeactivated
    }

    public private(set) var state: NotchDockState
    public private(set) var isHovering: Bool
    public private(set) var isActivityActive: Bool

    public init(
        initialState: NotchDockState = .collapsed,
        isHovering: Bool = false,
        isActivityActive: Bool = false
    ) {
        self.state = initialState
        self.isHovering = isHovering
        self.isActivityActive = isActivityActive
    }

    /// Applies an event and returns the resulting `NotchDockState`.
    @discardableResult
    public mutating func handle(_ event: Event) -> NotchDockState {
        switch event {
        case .hoverEntered:
            isHovering = true
            if state == .collapsed {
                state = .peek
            }

        case .hoverExited:
            isHovering = false
            if state == .peek && !isActivityActive {
                state = .collapsed
            }

        case .activityChanged(let active):
            isActivityActive = active
            if active {
                if state == .collapsed {
                    state = .peek
                }
            } else {
                if state == .peek && !isHovering {
                    state = .collapsed
                }
            }

        case .expand:
            state = .expanded

        case .collapse:
            switch state {
            case .expanded:
                state = isActivityActive ? .peek : .collapsed
            case .peek:
                isHovering = false
                state = .collapsed
            case .collapsed:
                break
            }

        case .toggleExpand:
            if state == .expanded {
                handle(.collapse)
            } else {
                handle(.expand)
            }

        case .dockModeDeactivated:
            isHovering = false
            state = .collapsed
        }

        return state
    }

    /// Determines whether the notch `NSPanel` should pass mouse events straight through to windows underneath.
    ///
    /// - When collapsed, the panel is always click-through so it never intercepts clicks outside the notch.
    /// - When peeked or expanded, the panel accepts pointer events only while the cursor is within the
    ///   active interactive notch surface.
    public func shouldIgnoreMouseEvents(cursorInInteractiveRect: Bool) -> Bool {
        switch state {
        case .collapsed:
            return true
        case .peek, .expanded:
            return !cursorInInteractiveRect
        }
    }
}
