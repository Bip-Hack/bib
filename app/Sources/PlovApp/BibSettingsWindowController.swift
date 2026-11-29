import AppKit
import Observation
import PlovCore
import SwiftUI

/// Bridges the selected Settings tab cleanly between imperative AppKit callers
/// (menu bar, notch, `.bibOpenSettings` notifications) and `BibSettingsView`.
@MainActor
@Observable
final class BibSettingsSelection {
    var tab: BibSettingsTab = .general
}

/// Hosts `BibSettingsView` in a compact, dark frosted-glass macOS window (`760 × 540 pt`)
/// modeled on Handy's lightweight settings window. Can be opened from the Menu Bar, Notch,
/// `⌘,`, or any worker via `Notification.Name.bibOpenSettings`.
@MainActor
final class BibSettingsWindowController: NSObject, NSWindowDelegate {
    private let store: BibSettingsStore
    private let appState: PlovAppState
    private let selection = BibSettingsSelection()
    private let onOpenFullHUD: @MainActor () -> Void

    private var window: NSWindow?

    init(
        store: BibSettingsStore,
        appState: PlovAppState,
        onOpenFullHUD: @escaping @MainActor () -> Void
    ) {
        self.store = store
        self.appState = appState
        self.onOpenFullHUD = onOpenFullHUD
        super.init()
    }

    var isVisible: Bool {
        window?.isVisible ?? false
    }

    func show(tab: BibSettingsTab? = nil) {
        if let tab {
            selection.tab = tab
        }
        let targetWindow = ensureWindow()
        targetWindow.title = selection.tab == .info ? "About BIP" : "BIP Settings"
        NSApp.activate(ignoringOtherApps: true)
        targetWindow.makeKeyAndOrderFront(nil)
        Task { @MainActor [weak self] in
            await self?.store.refreshModelsStatus()
            await self?.store.refreshHistory()
        }
    }

    func close() {
        window?.orderOut(nil)
    }

    func stop() {
        window?.close()
        window = nil
    }

    /// Renders the live Settings window content view to a PNG file (for visual QA & review).
    @discardableResult
    func saveSnapshot(to url: URL) -> Bool {
        guard let contentView = window?.contentView else { return false }
        contentView.layoutSubtreeIfNeeded()
        let bounds = contentView.bounds
        guard bounds.width > 0, bounds.height > 0,
              let rep = contentView.bitmapImageRepForCachingDisplay(in: bounds) else {
            return false
        }
        contentView.cacheDisplay(in: bounds, to: rep)
        guard let png = rep.representation(using: .png, properties: [:]) else { return false }
        do {
            try png.write(to: url)
            return true
        } catch {
            return false
        }
    }

    private func ensureWindow() -> NSWindow {
        if let existing = window {
            return existing
        }

        let initialSize = NSSize(width: 780, height: 604)
        let styleMask: NSWindow.StyleMask = [
            .titled,
            .closable,
            .miniaturizable,
            .resizable,
            .fullSizeContentView
        ]
        let win = NSWindow(
            contentRect: NSRect(origin: .zero, size: initialSize),
            styleMask: styleMask,
            backing: .buffered,
            defer: false
        )
        win.title = "BIP Settings"
        win.titleVisibility = .hidden
        win.titlebarAppearsTransparent = true
        win.isOpaque = false
        win.backgroundColor = NSColor(calibratedWhite: 0.08, alpha: 0.96)
        win.appearance = NSAppearance(named: .darkAqua)
        win.isMovableByWindowBackground = true
        win.isReleasedWhenClosed = false
        win.minSize = NSSize(width: 700, height: 500)
        win.maxSize = NSSize(width: 980, height: 780)
        win.collectionBehavior = [.moveToActiveSpace, .fullScreenAuxiliary]
        win.delegate = self

        let rootView = BibSettingsRootHostView(
            store: store,
            appState: appState,
            selection: selection,
            onOpenFullHUD: onOpenFullHUD
        )
        let hostingView = NSHostingView(rootView: rootView)
        hostingView.frame = NSRect(origin: .zero, size: initialSize)
        hostingView.autoresizingMask = [.width, .height]
        win.contentView = hostingView
        win.center()

        self.window = win
        return win
    }
}

private struct BibSettingsRootHostView: View {
    let store: BibSettingsStore
    let appState: PlovAppState
    @Bindable var selection: BibSettingsSelection
    let onOpenFullHUD: @MainActor () -> Void

    var body: some View {
        BibSettingsView(
            store: store,
            appState: appState,
            selectedTab: $selection.tab,
            onOpenFullHUD: onOpenFullHUD
        )
    }
}
