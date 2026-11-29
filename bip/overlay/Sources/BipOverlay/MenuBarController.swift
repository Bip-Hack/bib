import AppKit
import BipOverlayCore

/// What the menu's command rows do; wired up by the app delegate.
struct MenuBarActions {
    let listenNow: @MainActor () -> Void
    let askBip: @MainActor () -> Void
    let setHandsFree: @MainActor (Bool) -> Void
    let toggleHandsFree: @MainActor () -> Void
    let setWanderingPet: @MainActor (Bool) -> Void
    let toggleWanderingPet: @MainActor () -> Void
    let resetMascotPosition: @MainActor () -> Void
    let openDashboard: @MainActor () -> Void
    let runDemoPreview: @MainActor () -> Void
    let quit: @MainActor () -> Void
}

/// Menu bar presence for Bip: a standard `NSStatusItem` whose `NSMenu` is laid out like the system's own
/// menu bar modules (Wi-Fi, Focus, Display): a bold title with a switch, circle-icon rows, quiet values.
///
/// The menu window, its material, corner radius, position and dismissal come from AppKit; the rows are
/// AppKit controls with system fonts and semantic colors. Menu tracking never activates the process,
/// which keeps the IPC_CONTRACT.md focus rule: the user's front window stays the Accessibility target.
@MainActor
final class MenuBarController: NSObject {
    private let statusItem: NSStatusItem
    private let menu = NSMenu()
    private let content = BipMenuContent()
    private var items: [NSMenuItem] = []
    private weak var viewModel: OverlayViewModel?
    private let actions: MenuBarActions

    init(viewModel: OverlayViewModel, actions: MenuBarActions) {
        self.statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        self.viewModel = viewModel
        self.actions = actions
        super.init()

        if let button = statusItem.button {
            // Template glyph + title: the system tints and highlights it like every other extra.
            button.image = NSImage(systemSymbolName: "cursorarrow", accessibilityDescription: nil)
            button.title = "Bip"
            button.imagePosition = .imageLeading
            button.setAccessibilityLabel("Bip")
        }

        content.header.onToggle = { [weak viewModel] isOn in
            viewModel?.setActive(isOn)
        }
        content.handsFree.onToggle = actions.setHandsFree
        content.handsFree.onClick = actions.toggleHandsFree
        content.wanderingPet.onToggle = actions.setWanderingPet
        content.wanderingPet.onClick = actions.toggleWanderingPet
        content.mascot.onClick = { [weak viewModel] in
            guard let viewModel else { return }
            viewModel.setMascotEnabled(!viewModel.menu.mascotEnabled)
        }
        content.bubbles.onClick = { [weak viewModel] in
            guard let viewModel else { return }
            viewModel.setSpeechBubblesEnabled(!viewModel.menu.speechBubblesEnabled)
        }
        content.mascotStyle.onClick = { [weak viewModel] in
            _ = viewModel?.cycleMascotStyle()
        }
        content.resetMascotPosition.onClick = actions.resetMascotPosition
        content.listen.onClick = actions.listenNow
        content.askBip.onClick = actions.askBip
        content.dashboard.onClick = actions.openDashboard
        content.demo.onClick = actions.runDemoPreview
        content.quit.onClick = actions.quit

        for element in content.elements {
            let item: NSMenuItem
            if let view = element.view {
                item = NSMenuItem()
                item.view = view
                if view === content.quit {
                    // ⌘Q while the menu is open.
                    item.keyEquivalent = "q"
                    item.target = self
                    item.action = #selector(quit)
                }
            } else {
                item = .separator()
            }
            menu.addItem(item)
            items.append(item)
        }

        menu.autoenablesItems = false
        menu.minimumWidth = MenuMetrics.width
        statusItem.menu = menu

        apply(viewModel.menuPresentation)
        viewModel.onMenuPresentationChange = { [weak self] presentation in
            self?.apply(presentation)
        }
    }

    func tearDown() {
        viewModel?.onMenuPresentationChange = nil
        NSStatusBar.system.removeStatusItem(statusItem)
    }

    /// Updates the rows in place, so an open menu follows Bip live without flicker.
    private func apply(_ model: MenuBarPresentation) {
        content.apply(model)
        for (item, element) in zip(items, content.elements) where item.isHidden != element.isHidden {
            item.isHidden = element.isHidden
        }
    }

    @objc private func quit() {
        actions.quit()
    }
}
