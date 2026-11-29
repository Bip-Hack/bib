import AppKit
import BipOverlayCore
import SwiftUI

/// Quick-action chip displayed beneath the Command Bar input field.
struct CommandBarQuickAction: Identifiable, Equatable {
    let id: String
    let title: String
    let symbol: String

    static let defaults: [CommandBarQuickAction] = [
        CommandBarQuickAction(id: "split", title: "Split Chrome & Notes", symbol: "rectangle.split.2x1"),
        CommandBarQuickAction(id: "screen", title: "What's on my screen?", symbol: "eye"),
        CommandBarQuickAction(id: "spotify", title: "Open Spotify & play", symbol: "music.note"),
        CommandBarQuickAction(id: "darkmode", title: "Toggle Dark Mode", symbol: "moon.stars"),
    ]
}

@MainActor
@Observable
final class CommandBarState {
    var query: String = ""
    /// Incremented every time the panel opens so the SwiftUI `TextField` re-claims focus reliably.
    var focusToken: Int = 0
}

/// Spotlight/Raycast-style floating dark translucent Command Bar (`⌥⌘B` / Menu Bar "Ask Bip…").
/// Becomes key ONLY while the user is typing a command; immediately hides and restores focus to the
/// previously frontmost application on Enter, chip click, mic tap, Esc, or clicking outside.
@MainActor
final class CommandBarPanel: NSPanel, NSWindowDelegate {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }

    private let layout: CommandBarLayout
    private let barState = CommandBarState()
    private var previousFrontmostApp: NSRunningApplication?
    private var isDismissing = false

    private let onSubmitCommand: @MainActor (String) -> Void
    private let onTriggerListen: @MainActor () -> Void

    init(
        layout: CommandBarLayout = CommandBarLayout(),
        onSubmitCommand: @escaping @MainActor (String) -> Void,
        onTriggerListen: @escaping @MainActor () -> Void
    ) {
        self.layout = layout
        self.onSubmitCommand = onSubmitCommand
        self.onTriggerListen = onTriggerListen

        super.init(
            contentRect: NSRect(origin: .zero, size: layout.panelSize),
            styleMask: [.borderless, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )

        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        level = .floating
        hidesOnDeactivate = false
        isMovable = false
        isFloatingPanel = true
        isReleasedWhenClosed = false
        animationBehavior = .utilityWindow
        collectionBehavior = [
            .canJoinAllSpaces,
            .fullScreenAuxiliary,
            .transient,
            .ignoresCycle,
        ]
        delegate = self

        let rootView = CommandBarView(
            state: barState,
            size: layout.panelSize,
            onSubmit: { [weak self] text in
                self?.submit(text)
            },
            onMicTap: { [weak self] in
                self?.switchToVoice()
            },
            onCancel: { [weak self] in
                self?.dismiss(restorePreviousApp: true)
            }
        )
        let hostingView = NSHostingView(rootView: rootView)
        hostingView.sizingOptions = []
        hostingView.frame = NSRect(origin: .zero, size: layout.panelSize)
        hostingView.autoresizingMask = [.width, .height]
        contentMinSize = layout.panelSize
        contentMaxSize = layout.panelSize
        contentView = hostingView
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

    /// Toggles the Command Bar: dismisses if currently visible, otherwise presents and focuses it.
    func toggle() {
        if isVisible {
            dismiss(restorePreviousApp: true)
        } else {
            present()
        }
    }

    /// Presents the Command Bar centered near the upper third of the active screen and focuses input.
    func present() {
        isDismissing = false

        // Remember the user's current frontmost app so we restore it as the Accessibility target on submit/Esc.
        if let front = NSWorkspace.shared.frontmostApplication,
           front.processIdentifier != ProcessInfo.processInfo.processIdentifier
        {
            previousFrontmostApp = front
        }

        let targetScreen = activeScreen()
        if let targetScreen {
            let frame = layout.appKitFrame(screenFrame: targetScreen.frame, visibleFrame: targetScreen.visibleFrame)
            contentMinSize = frame.size
            contentMaxSize = frame.size
            setFrame(frame, display: true)
            contentView?.frame = NSRect(origin: .zero, size: frame.size)
        }

        barState.query = ""

        NSApp.activate()
        makeKeyAndOrderFront(nil)

        // Bump focus after the window is key so SwiftUI assigns first responder reliably on every open.
        Task { @MainActor [weak self] in
            self?.barState.focusToken &+= 1
        }
    }

    /// Hides the Command Bar cleanly and restores focus to the user's previous app when requested.
    func dismiss(restorePreviousApp: Bool) {
        guard !isDismissing else { return }
        isDismissing = true
        defer { isDismissing = false }

        let appToRestore = previousFrontmostApp
        previousFrontmostApp = nil

        if isVisible {
            orderOut(nil)
        }

        if restorePreviousApp {
            if let appToRestore, !appToRestore.isTerminated {
                appToRestore.activate()
            }
            NSApp.deactivate()
        }
    }

    // MARK: - Keyboard & Focus Handling

    override func cancelOperation(_ sender: Any?) {
        dismiss(restorePreviousApp: true)
    }

    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        // kVK_Escape == 53
        if event.keyCode == 53 {
            dismiss(restorePreviousApp: true)
            return true
        }
        return super.performKeyEquivalent(with: event)
    }

    override func keyDown(with event: NSEvent) {
        // kVK_Escape == 53
        if event.keyCode == 53 {
            dismiss(restorePreviousApp: true)
            return
        }
        super.keyDown(with: event)
    }

    func windowDidResignKey(_ notification: Notification) {
        // Clicking outside dismisses cleanly without sending anything or overriding the newly clicked app.
        dismiss(restorePreviousApp: false)
    }

    // MARK: - Actions

    private func submit(_ rawText: String) {
        let trimmed = rawText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        barState.query = ""
        dismiss(restorePreviousApp: true)
        let submitHandler = onSubmitCommand
        Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(65))
            submitHandler(trimmed)
        }
    }

    private func switchToVoice() {
        barState.query = ""
        dismiss(restorePreviousApp: true)
        let listenHandler = onTriggerListen
        Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(50))
            listenHandler()
        }
    }

    private func activeScreen() -> NSScreen? {
        let pointer = NSEvent.mouseLocation
        return NSScreen.screens.first(where: { $0.frame.contains(pointer) })
            ?? NSScreen.main
            ?? NSScreen.screens.first
    }
}

// MARK: - SwiftUI Visual Effect Backdrop

private struct CommandBarGlassBackdrop: NSViewRepresentable {
    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = .hudWindow
        view.blendingMode = .behindWindow
        view.state = .active
        view.wantsLayer = true
        view.layer?.cornerRadius = 18.0
        view.layer?.masksToBounds = true
        return view
    }

    func updateNSView(_ nsView: NSVisualEffectView, context: Context) {
        nsView.state = .active
    }
}

// MARK: - Command Bar SwiftUI View

struct CommandBarView: View {
    @Bindable var state: CommandBarState
    let size: CGSize
    let onSubmit: (String) -> Void
    let onMicTap: () -> Void
    let onCancel: () -> Void

    @FocusState private var isInputFocused: Bool
    @State private var hoveredChipID: String?
    @State private var hoveringMic = false

    private var canSend: Bool {
        !state.query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 18.0, style: .continuous)

        VStack(spacing: 0) {
            // Input row
            HStack(spacing: 11) {
                Image(systemName: "sparkles")
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(BipTheme.cyanGradient)
                    .frame(width: 24, height: 24)
                    .shadow(color: BipTheme.cyan.opacity(0.45), radius: 6)

                TextField(
                    "",
                    text: $state.query,
                    prompt: Text("Ask Bip anything… (Enter to run, Esc to close)")
                        .foregroundStyle(Color.white.opacity(0.44))
                )
                .textFieldStyle(.plain)
                .font(.system(size: 15.5, weight: .medium, design: .rounded))
                .foregroundStyle(BipTheme.textPrimary)
                .focused($isInputFocused)
                .onSubmit {
                    if canSend {
                        onSubmit(state.query)
                    }
                }
                .accessibilityLabel("Ask Bip command input")

                // Mic button (⌥B)
                Button(action: onMicTap) {
                    HStack(spacing: 4) {
                        Image(systemName: "mic.fill")
                            .font(.system(size: 11.5, weight: .semibold))
                        Text(GlobalHotkey.pushToTalk.display)
                            .font(.system(size: 10.5, weight: .semibold, design: .rounded))
                    }
                    .foregroundStyle(hoveringMic ? BipTheme.cyan : BipTheme.textSecondary)
                    .padding(.horizontal, 9)
                    .padding(.vertical, 6)
                    .background(
                        Capsule(style: .continuous)
                            .fill(hoveringMic ? BipTheme.cyan.opacity(0.16) : Color.white.opacity(0.08))
                    )
                    .overlay(
                        Capsule(style: .continuous)
                            .stroke(hoveringMic ? BipTheme.cyan.opacity(0.45) : Color.white.opacity(0.12), lineWidth: 1.0)
                    )
                }
                .buttonStyle(.plain)
                .onHover { hoveringMic = $0 }
                .help("Listen Now (\(GlobalHotkey.pushToTalk.display))")
                .accessibilityLabel("Listen Now")

                // Send button
                Button(action: { onSubmit(state.query) }) {
                    Image(systemName: "arrow.up")
                        .font(.system(size: 13, weight: .bold))
                        .foregroundStyle(canSend ? Color(red: 0.03, green: 0.08, blue: 0.12) : Color.white.opacity(0.35))
                        .frame(width: 28, height: 28)
                        .background(
                            Circle()
                                .fill(canSend ? AnyShapeStyle(BipTheme.cyanGradient) : AnyShapeStyle(Color.white.opacity(0.09)))
                        )
                        .shadow(color: canSend ? BipTheme.cyan.opacity(0.4) : .clear, radius: 6)
                }
                .buttonStyle(.plain)
                .disabled(!canSend)
                .help("Run command (Enter)")
                .accessibilityLabel("Send command")
            }
            .padding(.horizontal, 16)
            .padding(.top, 16)
            .padding(.bottom, 13)

            Rectangle()
                .fill(Color.white.opacity(0.09))
                .frame(height: 1)
                .padding(.horizontal, 14)

            // Quick-action chips row
            HStack(spacing: 6) {
                ForEach(CommandBarQuickAction.defaults) { chip in
                    let hovered = hoveredChipID == chip.id
                    Button(action: { onSubmit(chip.title) }) {
                        HStack(spacing: 3.5) {
                            Image(systemName: chip.symbol)
                                .font(.system(size: 9.5, weight: .semibold))
                                .foregroundStyle(hovered ? BipTheme.cyan : BipTheme.cyan.opacity(0.85))
                            Text(chip.title)
                                .font(.system(size: 10.8, weight: .medium, design: .rounded))
                                .foregroundStyle(hovered ? Color.white : BipTheme.textSecondary)
                                .lineLimit(1)
                                .minimumScaleFactor(0.88)
                        }
                        .padding(.horizontal, 7.5)
                        .padding(.vertical, 6)
                        .background(
                            Capsule(style: .continuous)
                                .fill(hovered ? BipTheme.cyan.opacity(0.16) : Color.white.opacity(0.06))
                        )
                        .overlay(
                            Capsule(style: .continuous)
                                .stroke(hovered ? BipTheme.cyan.opacity(0.55) : Color.white.opacity(0.11), lineWidth: 1.0)
                        )
                    }
                    .buttonStyle(.plain)
                    .onHover { isOver in
                        hoveredChipID = isOver ? chip.id : (hoveredChipID == chip.id ? nil : hoveredChipID)
                    }
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 12)
        }
        .frame(width: size.width, height: size.height, alignment: .top)
        .background(
            ZStack {
                CommandBarGlassBackdrop()
                shape.fill(Color(red: 9.0 / 255.0, green: 13.0 / 255.0, blue: 22.0 / 255.0).opacity(0.80))
            }
        )
        .clipShape(shape)
        .overlay(
            shape.stroke(
                LinearGradient(
                    colors: [BipTheme.cyan.opacity(0.55), Color.white.opacity(0.14), BipTheme.cyanDeep.opacity(0.35)],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                ),
                lineWidth: 1.25
            )
        )
        .onExitCommand(perform: onCancel)
        .onAppear {
            isInputFocused = true
        }
        .onChange(of: state.focusToken) { _, _ in
            isInputFocused = true
        }
        .environment(\.colorScheme, .dark)
    }
}
