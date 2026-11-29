import AppKit
import BipOverlayCore
import SwiftUI

/// `NSHostingView` subclass that accepts first-mouse clicks so buttons inside a `.nonactivatingPanel`
/// respond on the very first click without ever activating `BipOverlay` or stealing focus.
@MainActor
private final class FirstMouseHostingView<Content: View>: NSHostingView<Content> {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool {
        true
    }
}

/// Compact, non-activating interactive floating confirmation card anchored cleanly right above the
/// bottom-right `MascotDockPanel`. Appears ONLY while `viewModel.state.activeConfirm != nil` and
/// lets the user click `Allow` or `Cancel` without stealing focus from the target application.
@MainActor
final class ConfirmActionPanel: NSPanel {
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
        ignoresMouseEvents = false
        level = NSWindow.Level(rawValue: NSWindow.Level.statusBar.rawValue + 2)
        hidesOnDeactivate = false
        canHide = false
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

    func installContent(
        viewModel: OverlayViewModel,
        layout: ConfirmActionLayout,
        onApprove: @escaping @MainActor () -> Void,
        onCancel: @escaping @MainActor () -> Void
    ) {
        let hostingView = FirstMouseHostingView(
            rootView: ConfirmActionCardView(
                viewModel: viewModel,
                layout: layout,
                onApprove: onApprove,
                onCancel: onCancel
            )
        )
        hostingView.sizingOptions = []
        hostingView.frame = NSRect(origin: .zero, size: frame.size)
        hostingView.autoresizingMask = [.width, .height]
        contentView = hostingView
    }

    /// Re-pins the confirmation card strictly inside `screen.visibleFrame` right above `dockLayout`.
    func pin(to screen: NSScreen, layout: ConfirmActionLayout, dockLayout: MascotDockLayout) {
        let targetFrame = layout.appKitFrame(
            screenFrame: screen.frame,
            visibleFrame: screen.visibleFrame,
            dockLayout: dockLayout
        )
        contentMinSize = targetFrame.size
        contentMaxSize = targetFrame.size
        setFrame(targetFrame, display: true)
        contentView?.frame = NSRect(origin: .zero, size: targetFrame.size)
    }
}

// MARK: - SwiftUI Confirmation Card

struct ConfirmActionCardView: View {
    let viewModel: OverlayViewModel
    let layout: ConfirmActionLayout
    let onApprove: () -> Void
    let onCancel: () -> Void

    @State private var hoveringAllow = false
    @State private var hoveringCancel = false

    var body: some View {
        let confirm = viewModel.state.activeConfirm
        let now = viewModel.now

        ZStack(alignment: .bottomTrailing) {
            if let confirm {
                let remainingSec = confirm.remainingSeconds(at: now)
                let fraction = confirm.remainingFraction(at: now)
                let cardShape = RoundedRectangle(cornerRadius: 16.0, style: .continuous)

                VStack(alignment: .leading, spacing: 10) {
                    // Header: crimson shield + label + live remaining seconds
                    HStack(spacing: 8) {
                        Image(systemName: "lock.shield.fill")
                            .font(.system(size: 14, weight: .bold))
                            .foregroundStyle(BipTheme.crimsonBright)
                            .shadow(color: BipTheme.crimson.opacity(0.6), radius: 5)

                        Text(confirm.isSecurityBlock ? "SECURITY LOCK" : "CONFIRM ACTION")
                            .font(.system(size: 11, weight: .heavy, design: .rounded))
                            .tracking(0.6)
                            .foregroundStyle(BipTheme.crimsonBright)

                        Spacer(minLength: 4)

                        Text("\(remainingSec)s")
                            .font(.system(size: 11.5, weight: .bold, design: .monospaced))
                            .monospacedDigit()
                            .foregroundStyle(Color.white.opacity(0.92))
                            .padding(.horizontal, 8)
                            .padding(.vertical, 3)
                            .background(
                                Capsule(style: .continuous)
                                    .fill(BipTheme.crimson.opacity(0.28))
                                    .overlay(
                                        Capsule(style: .continuous)
                                            .stroke(BipTheme.crimsonBright.opacity(0.55), lineWidth: 1.0)
                                    )
                            )
                    }

                    // Action summary
                    Text(confirm.summary)
                        .font(.system(size: 13.5, weight: .semibold, design: .rounded))
                        .foregroundStyle(BipTheme.textPrimary)
                        .lineLimit(2)
                        .truncationMode(.tail)
                        .fixedSize(horizontal: false, vertical: true)

                    // Live countdown progress bar
                    GeometryReader { geo in
                        ZStack(alignment: .leading) {
                            Capsule(style: .continuous)
                                .fill(Color.white.opacity(0.12))
                            Capsule(style: .continuous)
                                .fill(
                                    LinearGradient(
                                        colors: [BipTheme.crimson, BipTheme.crimsonBright],
                                        startPoint: .leading,
                                        endPoint: .trailing
                                    )
                                )
                                .frame(width: max(0.0, geo.size.width * fraction))
                        }
                    }
                    .frame(height: 3.5)

                    // Action buttons: Cancel + Allow
                    HStack(spacing: 8) {
                        Button(action: onCancel) {
                            HStack(spacing: 5) {
                                Image(systemName: "xmark")
                                    .font(.system(size: 11, weight: .bold))
                                Text("Cancel")
                                    .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                            }
                            .foregroundStyle(Color.white.opacity(hoveringCancel ? 0.96 : 0.82))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 7)
                            .background(
                                RoundedRectangle(cornerRadius: 9, style: .continuous)
                                    .fill(Color.white.opacity(hoveringCancel ? 0.16 : 0.09))
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 9, style: .continuous)
                                    .stroke(Color.white.opacity(hoveringCancel ? 0.28 : 0.16), lineWidth: 1.0)
                            )
                        }
                        .buttonStyle(.plain)
                        .onHover { hoveringCancel = $0 }
                        .accessibilityLabel("Cancel action")

                        Button(action: onApprove) {
                            HStack(spacing: 5) {
                                Image(systemName: "checkmark.shield.fill")
                                    .font(.system(size: 11.5, weight: .bold))
                                Text("Allow")
                                    .font(.system(size: 12.5, weight: .bold, design: .rounded))
                            }
                            .foregroundStyle(Color.white)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 7)
                            .background(
                                RoundedRectangle(cornerRadius: 9, style: .continuous)
                                    .fill(hoveringAllow ? BipTheme.emerald.opacity(0.95) : BipTheme.emerald.opacity(0.84))
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 9, style: .continuous)
                                    .stroke(Color.white.opacity(hoveringAllow ? 0.35 : 0.20), lineWidth: 1.0)
                            )
                            .shadow(color: BipTheme.emerald.opacity(hoveringAllow ? 0.45 : 0.25), radius: 6, y: 1)
                        }
                        .buttonStyle(.plain)
                        .onHover { hoveringAllow = $0 }
                        .accessibilityLabel("Allow action")
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 12)
                .background(
                    cardShape
                        .fill(Color(red: 12.0 / 255.0, green: 14.0 / 255.0, blue: 22.0 / 255.0).opacity(0.94))
                )
                .overlay(
                    cardShape
                        .stroke(BipTheme.crimsonBright.opacity(0.82), lineWidth: 1.5)
                )
                .shadow(color: BipTheme.crimson.opacity(0.32), radius: 10, y: 3)
                .padding(8)
                .transition(.scale(scale: 0.92, anchor: .bottomTrailing).combined(with: .opacity))
            }
        }
        .frame(
            width: layout.panelSize.width,
            height: layout.panelSize.height,
            alignment: .bottomTrailing
        )
        .clipped()
        .environment(\.colorScheme, .dark)
    }
}
