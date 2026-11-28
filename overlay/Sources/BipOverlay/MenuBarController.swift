import AppKit
import BipOverlayCore

/// What the menu's action rows do; wired up by the app delegate.
struct MenuBarActions {
    let openDashboard: @MainActor () -> Void
    let runDemoPreview: @MainActor () -> Void
    let quit: @MainActor () -> Void
}

/// Menu bar presence for Bip: a standard `NSStatusItem` and a standard `NSMenu`.
///
/// Everything is drawn by AppKit (system material, fonts, spacing, checkmarks, badges, key equivalents),
/// so it looks and behaves like any other macOS menu bar extra in light mode, dark mode and on macOS 26.
/// Menu tracking never activates the process, which keeps the IPC_CONTRACT.md focus rule intact:
/// the user's own front window stays the Accessibility target while the menu is open.
@MainActor
final class MenuBarController: NSObject {
    private let statusItem: NSStatusItem
    private let menu = NSMenu()
    private let header = MenuHeaderView()
    private let headerItem = NSMenuItem()
    private weak var viewModel: OverlayViewModel?
    private let actions: MenuBarActions
    private var shown: MenuBarPresentation?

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

        header.onToggle = { [weak viewModel] isOn in
            viewModel?.setActive(isOn)
        }
        headerItem.view = header

        menu.autoenablesItems = false
        menu.minimumWidth = 268
        statusItem.menu = menu

        render(viewModel.menuPresentation)
        viewModel.onMenuPresentationChange = { [weak self] presentation in
            self?.render(presentation)
        }
    }

    func tearDown() {
        viewModel?.onMenuPresentationChange = nil
        NSStatusBar.system.removeStatusItem(statusItem)
    }

    // MARK: - Menu Layout

    private func render(_ model: MenuBarPresentation) {
        guard model != shown else { return }
        shown = model

        header.update(title: model.title, subtitle: model.subtitle, tone: model.tone, isOn: model.isActive)

        menu.removeAllItems()
        menu.addItem(headerItem)
        menu.addItem(.separator())

        // Passive facts: model with the latest inference time, voice.
        let modelItem = infoItem(model.modelName, toolTip: [model.modelID, model.latencyDetail].compactMap { $0 }.joined(separator: " · "))
        if let latency = model.latencyBadge {
            modelItem.badge = NSMenuItemBadge(string: latency)
        }
        menu.addItem(modelItem)
        menu.addItem(infoItem("Voice: \(model.voiceName)", toolTip: model.voiceID))
        menu.addItem(.separator())

        menu.addItem(toggleItem("Desktop Mascot", isOn: model.mascotEnabled, action: #selector(toggleMascot)))
        menu.addItem(toggleItem("Speech Bubbles", isOn: model.speechBubblesEnabled, action: #selector(toggleSpeechBubbles)))

        if !model.recentActions.isEmpty {
            menu.addItem(.separator())
            menu.addItem(.sectionHeader(title: "Recent Actions"))
            for action in model.recentActions {
                let item = infoItem(action.label, toolTip: action.tool)
                item.badge = NSMenuItemBadge(string: action.msText)
                menu.addItem(item)
            }
        }

        menu.addItem(.separator())
        menu.addItem(commandItem("Open chDB Dashboard", action: #selector(openDashboard)))
        menu.addItem(commandItem("Run Demo Preview", action: #selector(runDemoPreview)))
        menu.addItem(.separator())
        menu.addItem(commandItem("Quit Bip", action: #selector(quit), keyEquivalent: "q"))
    }

    private func infoItem(_ title: String, toolTip: String?) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        item.isEnabled = false
        item.toolTip = toolTip?.isEmpty == false ? toolTip : nil
        return item
    }

    private func toggleItem(_ title: String, isOn: Bool, action: Selector) -> NSMenuItem {
        let item = commandItem(title, action: action)
        item.state = isOn ? .on : .off
        return item
    }

    private func commandItem(_ title: String, action: Selector, keyEquivalent: String = "") -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: keyEquivalent)
        item.target = self
        return item
    }

    // MARK: - Actions

    @objc private func toggleMascot() {
        guard let viewModel else { return }
        viewModel.setMascotEnabled(!viewModel.menu.mascotEnabled)
    }

    @objc private func toggleSpeechBubbles() {
        guard let viewModel else { return }
        viewModel.setSpeechBubblesEnabled(!viewModel.menu.speechBubblesEnabled)
    }

    @objc private func openDashboard() {
        actions.openDashboard()
    }

    @objc private func runDemoPreview() {
        actions.runDemoPreview()
    }

    @objc private func quit() {
        actions.quit()
    }
}

/// Menu header in the style of the system's own extras (Wi-Fi, Bluetooth, Focus):
/// name and one status line on the left, a standard `NSSwitch` on the right. AppKit controls only.
@MainActor
final class MenuHeaderView: NSView {
    var onToggle: (@MainActor (Bool) -> Void)?

    private let titleLabel = NSTextField(labelWithString: "")
    private let subtitleLabel = NSTextField(labelWithString: "")
    private let toggle = NSSwitch()

    /// Horizontal inset of standard menu item titles.
    private static let edgeInset: CGFloat = 14.0

    init() {
        super.init(frame: NSRect(x: 0, y: 0, width: 268, height: 46))
        autoresizingMask = [.width]

        titleLabel.font = .systemFont(ofSize: NSFont.systemFontSize, weight: .semibold)
        titleLabel.textColor = .labelColor

        subtitleLabel.font = .systemFont(ofSize: NSFont.smallSystemFontSize)
        subtitleLabel.textColor = .secondaryLabelColor
        subtitleLabel.lineBreakMode = .byTruncatingTail
        subtitleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        toggle.controlSize = .small
        toggle.target = self
        toggle.action = #selector(toggled(_:))
        toggle.setAccessibilityLabel("Bip")

        let labels = NSStackView(views: [titleLabel, subtitleLabel])
        labels.orientation = .vertical
        labels.alignment = .leading
        labels.spacing = 1.0

        for view in [labels, toggle] {
            view.translatesAutoresizingMaskIntoConstraints = false
            addSubview(view)
        }
        NSLayoutConstraint.activate([
            labels.leadingAnchor.constraint(equalTo: leadingAnchor, constant: Self.edgeInset),
            labels.centerYAnchor.constraint(equalTo: centerYAnchor),
            labels.trailingAnchor.constraint(lessThanOrEqualTo: toggle.leadingAnchor, constant: -10.0),
            toggle.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -Self.edgeInset),
            toggle.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("MenuHeaderView is created in code")
    }

    func update(title: String, subtitle: String, tone: MenuBarStatusTone, isOn: Bool) {
        titleLabel.stringValue = title
        subtitleLabel.stringValue = subtitle
        switch tone {
        case .blocked: subtitleLabel.textColor = .systemRed
        case .waiting: subtitleLabel.textColor = .systemOrange
        case .ready, .active, .cloud, .paused: subtitleLabel.textColor = .secondaryLabelColor
        }
        toggle.state = isOn ? .on : .off
    }

    @objc private func toggled(_ sender: NSSwitch) {
        onToggle?(sender.state == .on)
    }
}
